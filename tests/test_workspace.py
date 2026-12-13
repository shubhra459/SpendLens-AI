"""Offline API regression tests. No Gemini calls or external exchange rates."""
import csv
import io
from pathlib import Path
from decimal import Decimal

import pytest
from fastapi.testclient import TestClient
import workspace as w
from src.schemas import Receipt, LineItem

H={'X-SpendLens':'workspace'}

@pytest.fixture
def client(monkeypatch):
    # Keep tests stable even if the system date predates the demo receipt dates.
    real=w.build_report
    def same_currency(amount,source,target,date):
        assert source==target
        return {'converted_amount':Decimal(str(amount)), 'rate':Decimal(1),'rate_date':date,'provider':'Identity (no conversion)'}
    monkeypatch.setattr(w,'build_report',lambda records,target:real(records,target,converter=same_currency))
    with w._guard: w._sessions.clear()
    with TestClient(w.api) as c:
        assert c.get('/api/state').status_code==200
        yield c
    with w._guard: w._sessions.clear()

def demo(c):
    r=c.post('/api/demo',headers=H,json={'revision':0}); assert r.status_code==200,r.text
    return r.json()

def review_body(state,rid,**changes):
    r=next(r for r in state['records'] if r['id']==rid)
    data={'revision':state['revision'],'fields':r['current'].copy(),'items':r['current']['items'],'approve':True,'confirmed':True,'acknowledged':True,'note':'QA review'}
    data.update(changes); return data

def test_demo_reconciles(client):
    s=demo(client); r=s['report']; assert s['demo'] and len(s['records'])==5
    assert r['total']=='2205.00' and len(r['rows'])==3
    assert {g['group']:g['amount'] for g in r['summary']['categories']}=={'Transport':'1260.00','Food & Beverages':'945.00'}
    assert any('35.00' in x for x in s['records'][3]['warnings'])
    assert s['records'][4]['duplicates']

def test_duplicate_blocked(client):
    s=demo(client); r=client.post('/api/review/R005',headers=H,json=review_body(s,'R005'))
    assert r.status_code==400 and 'already approved' in r.json()['detail']

def test_edit_invalidates_and_reconciles(client):
    s=demo(client); body=review_body(s,'R001',approve=False); body['fields']['category']='Meals'
    r=client.post('/api/review/R001',headers=H,json=body); assert r.status_code==200,r.text
    s=r.json(); assert s['report'] is None and s['records'][0]['original']['category']=='Food & Beverages'
    assert s['records'][0]['current']['category']=='Meals' and len(s['records'][0]['history'])==1
    r=client.post('/api/report',headers=H,json={'revision':s['revision'],'currency':'INR'}); assert r.json()['report']['total']=='1680.00'

def test_stale_review_rejected(client):
    s=demo(client); body=review_body(s,'R001',approve=False)
    assert client.post('/api/review/R001',headers=H,json=body).status_code==200
    assert client.post('/api/review/R001',headers=H,json=body).status_code==409

def test_export_and_preview(client):
    demo(client); r=client.get('/api/export/report'); assert r.status_code==200
    rows=list(csv.DictReader(io.StringIO(r.content.decode('utf-8-sig')))); assert sum(Decimal(x['converted_total']) for x in rows)==Decimal('2205.00')
    assert client.get('/api/source/R001?preview=true').headers['content-type']=='image/png'
    assert client.get('/api/source/R001').content.startswith(b'%PDF')

def test_session_isolation(client):
    demo(client)
    with TestClient(w.api) as other:
        assert other.get('/api/state').json()['records']==[]
        assert other.get('/api/source/R001').status_code==404
        assert other.get('/api/export/report').status_code==400

def test_consent_and_cross_origin(client):
    assert client.post('/api/demo',json={'revision':0}).status_code==403
    assert client.post('/api/demo',headers={**H,'Origin':'https://other.example'},json={'revision':0}).status_code==403
    r=client.post('/api/upload',headers=H,files=[('files',('bad.png',b'bad','image/png'))]); assert r.status_code==400
    r=client.post('/api/ask',headers=H,json={'revision':0,'question':'Total?','consent':False}); assert r.status_code==400

def test_upload_and_corrupt_isolation(client,monkeypatch):
    real=w.process_batch
    stub=lambda data,mime:Receipt(merchant='QA',date='2026-12-02',currency='INR',subtotal=1,tax=0,total=1,field_confidence={'currency':'high'},items=[LineItem(description='QA',amount=1)])
    monkeypatch.setattr(w,'process_batch',lambda files:real(files,extractor=stub))
    data=(w.ROOT/'samples'/'02_transport.png').read_bytes()
    r=client.post('/api/upload',headers=H,data={'consent':'true'},files=[('files',('good.png',data,'image/png')),('files',('copy.png',data,'image/png')),('files',('bad.png',b'bad','image/png'))]); assert r.status_code==200,r.text
    s=r.json(); assert s['records'][0]['current'] and s['records'][1]['duplicates'] and s['records'][2]['error']

def test_qa_grounded(client,monkeypatch):
    s=demo(client); monkeypatch.setattr(w,'interpret_question',lambda question,rows:{'operation':'total','category':None,'merchant':None,'receipt_id':None,'original_currency':None,'date_from':None,'date_to':None})
    r=client.post('/api/ask',headers=H,json={'revision':s['revision'],'question':'Total?','consent':True}); assert r.status_code==200,r.text
    answer=r.json()['answer']; assert '2,205.00' in answer['message'] and answer['references']==['R001','R002','R003']

def test_clear(client):
    s=demo(client); r=client.post('/api/clear',headers=H,json={'revision':s['revision']}); assert r.json()['records']==[] and r.json()['report'] is None
