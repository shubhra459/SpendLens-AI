"""SpendLens browser workspace. Reuses existing Streamlit application's business logic.
Run with one Uvicorn worker. In-memory, cookie-isolated, expiring sessions.
"""
import secrets
import threading
import time
from pathlib import Path
from typing import Any
from urllib.parse import quote, urlsplit

import pymupdf
from fastapi import FastAPI, Request, UploadFile, File, Form, HTTPException
from fastapi.responses import FileResponse, JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.encoders import jsonable_encoder
from pydantic import BaseModel, Field
from app import (TEXT_FIELDS, AMOUNT_FIELDS, TARGETS, corrected_receipt, approval_error,
                 possible_duplicates, review_warnings, build_report, csv_bytes)
from src.batch import process_batch, prepare_document
from src.analytics import summarize_expenses
from src.expense_qa import interpret_question, execute_plan
from src.schemas import Receipt, LineItem

ROOT = Path(__file__).resolve().parent / 'webui'
MAX_BODY = 32 * 1024 * 1024
TTL = 3600
MAX_SESSIONS = 16
api = FastAPI(title='SpendLens AI Workspace', docs_url=None, redoc_url=None, openapi_url=None)
api.mount('/assets', StaticFiles(directory=ROOT), name='assets')
_sessions = {}
_guard = threading.RLock()

@api.middleware('http')
async def security(request, call_next):
    if request.method == 'POST':
        if request.headers.get('x-spendlens') != 'workspace':
            return JSONResponse({'detail':'Open the workspace to perform this action.'}, 403)
        origin = request.headers.get('origin')
        if origin and urlsplit(origin).netloc != request.headers.get('host'):
            return JSONResponse({'detail':'Cross-origin request rejected.'}, 403)
        try:
            if int(request.headers.get('content-length', '0')) > MAX_BODY:
                return JSONResponse({'detail':'Batch exceeds 30 MB.'}, 413)
        except ValueError:
            return JSONResponse({'detail':'Invalid request.'}, 400)
    response = await call_next(request)
    response.headers['Cache-Control'] = 'no-store'
    response.headers['X-Content-Type-Options'] = 'nosniff'
    response.headers['X-Frame-Options'] = 'DENY'
    response.headers['Referrer-Policy'] = 'no-referrer'
    response.headers['Content-Security-Policy'] = "default-src 'self'; script-src 'self'; style-src 'self' 'unsafe-inline'; img-src 'self' blob: data:; connect-src 'self'; frame-src 'self'; object-src 'none'; base-uri 'none'; frame-ancestors 'none'"
    return response

def new_state():
    return {'records': [], 'report': None, 'demo': False, 'revision': 0,
            'lock': threading.RLock(), 'seen': time.monotonic()}

def session(request, create=False):
    token = request.cookies.get('spendlens_sid')
    with _guard:
        now = time.monotonic()
        for key, state in list(_sessions.items()):
            if now-state['seen'] > TTL and state['lock'].acquire(blocking=False):
                try: _sessions.pop(key, None)
                finally: state['lock'].release()
        if token in _sessions:
            state = _sessions[token]
            state['seen'] = now
            return token, state
        if not create:
            raise HTTPException(409, 'Session expired. Reload the workspace.')
        if len(_sessions) >= MAX_SESSIONS:
            raise HTTPException(503, 'Workspace is busy. Try again later.')
        token = secrets.token_urlsafe(32)
        state = new_state()
        _sessions[token] = state
        return token, state

def serial_record(r, records):
    current = r.get('current')
    return {'id':r['id'], 'source':r['source'], 'approved':r['approved'],
            'confirmed':r['confirmed'], 'note':r['note'], 'error':r['error'],
            'current':current.model_dump(mode='json') if current else None,
            'original':r['original'].model_dump(mode='json') if r['original'] else None,
            'history':r['history'], 'warnings':review_warnings(current,r['confirmed']) if current else [],
            'duplicates':possible_duplicates(r,current,records) if current else [],
            'is_pdf':r['source'].lower().endswith('.pdf')}

def public_state(s):
    report = s['report']
    out = None
    if report:
        target, rows, errors, total = report
        summary = summarize_expenses(rows,target)
        if summary['total'] != total:
            raise HTTPException(500,'Report reconciliation failed.')
        for group in summary['categories'] + summary['weeks']:
            group['amount'] = str(group['amount'])
        summary['total'] = str(summary['total'])
        out = {'currency':target, 'rows':rows, 'errors':errors,'total':str(total),'summary':summary}
    return {'records':[serial_record(r,s['records']) for r in s['records']], 'report':out,
            'demo':s['demo'], 'revision':s['revision'], 'targets':TARGETS}

def replace(s, files, results, demo=False):
    s['records'] = []
    for i,(result,(_,data)) in enumerate(zip(results,files),1):
        original = result['receipt']
        s['records'].append({**result,'id':f'R{i:03d}','data':data,'original':original,
            'current':original.model_copy(deep=True) if original else None,
            'approved':False,'confirmed':False,'note':'','history':[]})
    s.update(report=None,demo=demo,revision=s['revision']+1)

def find(s,rid):
    r = next((r for r in s['records'] if r['id']==rid),None)
    if r is None: raise HTTPException(404,'Receipt not found in this session.')
    return r

def check_revision(s,revision):
    if s['revision'] != revision: raise HTTPException(409,'Workspace changed. Refresh before editing.')

@api.get('/')
def home(): return FileResponse(ROOT/'index.html')

@api.get('/api/state')
def get_state(request:Request):
    token,s = session(request,True)
    with s['lock']:
        response = JSONResponse(jsonable_encoder(public_state(s)))
    response.set_cookie('spendlens_sid',token,httponly=True,samesite='strict',secure=request.url.scheme=='https',max_age=TTL)
    return response

@api.post('/api/upload')
def upload(request:Request, files:list[UploadFile]=File(...), consent:bool=Form(False)):
    _,s=session(request)
    if not consent: raise HTTPException(400,'Consent is required before sending documents to Gemini.')
    if not 1<=len(files)<=15: raise HTTPException(400,'Choose 1–15 files.')
    data=[]; size=0
    for f in files:
        raw=f.file.read(10*1024*1024+1)
        if len(raw)>10*1024*1024: raise HTTPException(413,'Individual file exceeds 10 MB.')
        size+=len(raw)
        if size>30*1024*1024: raise HTTPException(413,'Batch exceeds 30 MB.')
        name=(f.filename or 'receipt').replace('\\','/').split('/')[-1][:200]
        data.append((name,raw))
    with s['lock']:
        try: results=process_batch(data)
        except Exception as exc: raise HTTPException(503,f'Extraction unavailable ({type(exc).__name__}). Previous batch preserved.') from None
        replace(s,data,results)
        return public_state(s)

class Revision(BaseModel): revision:int
class Review(Revision):
    fields:dict[str,Any]
    items:list[dict[str,Any]]=Field(max_length=300)
    approve:bool=False
    confirmed:bool=False
    acknowledged:bool=False
    note:str=Field(default='',max_length=2000)
class Report(Revision): currency:str
class Question(Revision):
    question:str=Field(min_length=1,max_length=500)
    consent:bool=False

@api.post('/api/review/{rid}')
def review(request:Request,rid:str,body:Review):
    _,s=session(request)
    with s['lock']:
        check_revision(s,body.revision); r=find(s,rid)
        if r['error'] or not r['original']: raise HTTPException(400,'Failed receipt cannot be reviewed.')
        try:
            candidate=corrected_receipt(r['original'],body.fields,body.items)
            if body.approve:
                error=approval_error(r,candidate,s['records'],body.confirmed,body.acknowledged,body.note)
                if error: raise ValueError(error)
        except ValueError as exc: raise HTTPException(400,str(exc)) from None
        r['history'].append({'before':r['current'].model_dump(mode='json'),'after':candidate.model_dump(mode='json'),'approved':body.approve,'note':body.note})
        r.update(current=candidate,approved=body.approve,confirmed=body.confirmed,note=body.note)
        s['report']=None; s['revision']+=1
        return public_state(s)

@api.post('/api/report')
def report(request:Request,body:Report):
    _,s=session(request)
    with s['lock']:
        check_revision(s,body.revision)
        if body.currency not in TARGETS: raise HTTPException(400,'Unsupported reporting currency.')
        if not any(r['approved'] for r in s['records']): raise HTTPException(400,'Approve at least one receipt first.')
        s['report']=(body.currency,*build_report(s['records'],body.currency)); s['revision']+=1
        return public_state(s)

@api.post('/api/ask')
def ask(request:Request,body:Question):
    _,s=session(request)
    with s['lock']:
        check_revision(s,body.revision)
        if not body.consent: raise HTTPException(400,'Consent is required before sending the question to Gemini.')
        rows=s['report'][1] if s['report'] else []
        review_rows=[{'receipt_id':r['id'],'issues':[r['error']] if r['error'] else review_warnings(r['current'],r['confirmed']), 'duplicates':possible_duplicates(r,r['current'],s['records']) if r['current'] else []} for r in s['records']]
        try:
            plan=interpret_question(body.question,rows)
            answer=execute_plan(plan,rows,review_rows)
        except ValueError as exc: raise HTTPException(400,str(exc)) from None
        except Exception as exc: raise HTTPException(503,f'AI assistant unavailable ({type(exc).__name__}). Your data is unchanged.') from None
        return {'plan':plan,'answer':answer,'excluded':len(s['report'][2]) if s['report'] else 0}

@api.get('/api/source/{rid}')
def source(request:Request,rid:str,preview:bool=False):
    _,s=session(request)
    with s['lock']:
        r=find(s,rid)
        if r['error']: raise HTTPException(400,'Invalid document.')
        data=r['data']; name=r['source']
        if preview:
            mime=prepare_document(name,data)
            if mime=='application/pdf':
                with pymupdf.open(stream=data,filetype='pdf') as doc:
                    page=doc[0]; scale=min(2,1200/max(page.rect.width,page.rect.height)); data=page.get_pixmap(matrix=pymupdf.Matrix(scale,scale),alpha=False).tobytes('png')
                mime='image/png'
            return Response(data,media_type=mime)
        return Response(data,media_type='application/octet-stream',headers={'Content-Disposition':"attachment; filename*=UTF-8''"+quote(name,safe='')})

@api.get('/api/export/{kind}')
def export(request:Request,kind:str):
    _,s=session(request)
    with s['lock']:
        if kind=='report': rows=s['report'][1] if s['report'] else []
        elif kind=='draft':
            rows=[{'receipt_id':r['id'],'source':r['source'],'status':'Approved' if r['approved'] else 'Needs review','merchant':r['current'].merchant or '', 'receipt_date':r['current'].date or '', 'original_currency':r['current'].currency or '', 'original_total':str(r['current'].total) if r['current'].total is not None else '', 'warnings':'; '.join(review_warnings(r['current'],r['confirmed']))} for r in s['records'] if r['current']]
        else: raise HTTPException(404,'Unknown export.')
        if not rows: raise HTTPException(400,'No rows to export.')
        return Response(csv_bytes(rows),media_type='text/csv',headers={'Content-Disposition':f'attachment; filename="spendlens_{kind}.csv"'})

@api.post('/api/clear')
def clear(request:Request,body:Revision):
    _,s=session(request)
    with s['lock']:
        check_revision(s,body.revision); replace(s,[],[]); return public_state(s)

@api.post('/api/demo')
def demo(request:Request,body:Revision):
    _,s=session(request)
    with s['lock']:
        check_revision(s,body.revision)
        specs=[
            ('01_cafe.pdf','Northstar Demo Cafe','Food & Beverages',500,25,525,[('Coffee',2,100,200),('Sandwich',2,150,300)]),
            ('02_transport.png','Northstar Demo Transit','Transport',1200,60,1260,[('Airport taxi',1,1200,1200)]),
            ('03_cafe.pdf','Northstar Demo Cafe','Food & Beverages',400,20,420,[('Lunch',2,200,400)]),
            ('04_mismatch.pdf','Northstar Demo Supplies','Office Supplies',300,15,350,[('Notebook',3,100,300)]),
            ('05_duplicate_transport.png','Northstar Demo Transit','Transport',1200,60,1260,[('Airport taxi',1,1200,1200)])]
        files=[(n,(ROOT/'samples'/n).read_bytes()) for n,*_ in specs]
        from src.duplicates import file_fingerprint
        by_hash={}
        for i,((name,data),(_,merchant,category,sub,tax,total,items)) in enumerate(zip(files,specs),1):
            by_hash.setdefault(file_fingerprint(data),Receipt(merchant=merchant,date=f'2026-12-{i:02d}',receipt_number=f'DEMO-{i:03d}',currency='INR',category=category,payment_method='Card',subtotal=sub,tax=tax,discount=0,total=total,items=[LineItem(description=desc,quantity=qty,unit_price=unit,amount=amt) for desc,qty,unit,amt in items],field_confidence={}))
        results=process_batch(files,extractor=lambda data,mime:by_hash[file_fingerprint(data)].model_copy(deep=True))
        replace(s,files,results,True)
        for r in s['records'][:3]: r.update(approved=True,confirmed=True,note='Pre-approved synthetic demo record')
        s['report']=('INR',*build_report(s['records'],'INR'))
        return public_state(s)
