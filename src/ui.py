"""Static presentation layer. Never interpolate receipt text into HTML."""

CSS = """
<style>
.st-key-spendlens_header {margin-bottom: 1rem;}
.sl-hero {box-sizing:border-box; padding: 1.65rem 1.8rem;
  border: 1px solid #29435a; border-radius: 18px;
  background: linear-gradient(118deg,#0b1628 5%,#10283a 100%);
  color:#f8fafc; margin:0 0 1rem;}
.sl-hero .sl-kicker {color:#5eead4; font-size:.72rem; font-weight:700;
  letter-spacing:.16em; text-transform:uppercase; margin:0 0 .65rem;}
.sl-hero h1 {font-size:clamp(1.8rem,4vw,2.8rem); line-height:1.12;
  color:#f8fafc; margin:0 0 .45rem; padding:0; font-weight:750;}
.sl-hero p {color:#c6d5e5; font-size:1rem; margin:0; line-height:1.6;}
.sl-hero .sl-tags {display:flex; flex-wrap:wrap; gap:.45rem; margin-top:1rem;}
.sl-hero .sl-tag {border:1px solid #39556a; border-radius:999px;
  color:#d6e8f5; padding:.26rem .65rem; font-size:.73rem;}
[data-testid="stMetric"] {border:1px solid rgba(125,145,165,.28);
  border-radius:14px; padding:1rem 1.15rem; min-height:100px;}
[data-testid="stMetricLabel"] {font-weight:600;}
[data-testid="stMetricValue"] {font-variant-numeric:tabular-nums;}
[data-testid="stForm"] {border-radius:14px;}
[data-testid="stSidebar"] {border-right:1px solid rgba(125,145,165,.20);}
[data-testid="stFileUploaderDropzone"] {border-radius:12px;}
[data-testid="stButton"] button, [data-testid="stDownloadButton"] button,
[data-testid="stFormSubmitButton"] button {border-radius:9px; font-weight:600;}
[data-testid="stMainBlockContainer"] {max-width:1440px; padding-top:2.6rem;}
@media(max-width:640px) {
  .sl-hero {padding:1.15rem;}
  [data-testid="stMainBlockContainer"] {padding-left:1rem; padding-right:1rem;}
  [data-testid="stMetric"] {padding:.75rem;}
}
</style>
"""


def apply_style(st):
    st.markdown(CSS, unsafe_allow_html=True)


def render_brand(st):
    st.markdown('''<div class="sl-hero">
      <div class="sl-kicker">Receipt intelligence / Expense workspace</div>
      <h1>SpendLens AI</h1>
      <p>From receipts to reviewed, traceable spending insights.</p>
      <div class="sl-tags"><span class="sl-tag">AI extraction</span>
      <span class="sl-tag">Independent validation</span>
      <span class="sl-tag">Human review</span></div></div>''', unsafe_allow_html=True)


def render_empty_state(st):
    st.subheader("Your expense workspace")
    st.write("Start by adding receipts in the sidebar. Review the extracted values before including them in your report.")
    cols = st.columns(3)
    for col, title, text in zip(cols, ("01 / Upload", "02 / Review", "03 / Analyze"),
        ("Add receipt images or PDFs and grant extraction consent.",
         "Check source values, warnings and possible duplicates.",
         "Generate an expense report, explore charts and ask questions.")):
        with col:
            st.markdown(f"**{title}**")
            st.caption(text)
