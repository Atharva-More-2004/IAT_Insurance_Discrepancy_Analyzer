const files = [null, null];
const cards = [...document.querySelectorAll('.upload-card')];
const submit = document.querySelector('#submit');
let busy = false;
let ingestedUploadId = null;
function invalidateIngestion() {
  viewGeneration++; activeAnalysisId=null; analysisPanel.replaceChildren();
  ingestedUploadId = null;
  submit.disabled = true;
  document.querySelector('#result-view').hidden = true;
  document.querySelector('#results').replaceChildren();
  document.querySelector('#analysis-note').hidden = true;
  document.querySelector('#ingestion-status').textContent = 'Choose both PDFs. Preparation starts automatically.';
  document.querySelector('#step-upload').classList.add('current');
  document.querySelector('#step-result').classList.remove('current');
}
function choose(index, candidates) {
  if (busy) return;
  const card = cards[index], error = card.querySelector('.slot-error');
  error.textContent = '';
  if (candidates.length !== 1) { error.textContent = 'Choose one PDF for this slot.'; return; }
  const file = candidates[0];
  if (!/\.pdf$/i.test(file.name)) { error.textContent = 'Please choose a PDF file.'; return; }
  if (!file.size || file.size > 20 * 1024 * 1024) { error.textContent = 'Choose a nonempty PDF up to 20 MB.'; return; }
  invalidateIngestion();
  document.querySelector('#retry').hidden = true;
  document.querySelector('#error').hidden = true;
  files[index] = file;
  card.querySelector('.selected-name').textContent = file.name;
  card.querySelector('.selected').hidden = false;
  if (files.every(Boolean)) ingestPair();
}
cards.forEach((card, index) => {
  const input = card.querySelector('input');
  input.onchange = () => choose(index, [...input.files]);
  card.querySelector('.remove').onclick = () => {
    if (busy) return;
    files[index] = null; input.value = ''; card.querySelector('.selected').hidden = true;
    card.querySelector('.slot-error').textContent = '';
    invalidateIngestion(); document.querySelector('#retry').hidden = true;
  };
  card.ondragover = event => { event.preventDefault(); if (!busy) card.classList.add('dragging'); };
  card.ondragleave = () => card.classList.remove('dragging');
  card.ondrop = event => { event.preventDefault(); card.classList.remove('dragging'); choose(index, [...event.dataTransfer.files]); };
});
function setBusy(value) {
  busy = value; submit.disabled = value || !ingestedUploadId;
  cards.forEach(card => card.querySelectorAll('input, button').forEach(control => control.disabled = value));
  document.querySelector('#progress').hidden = !value;
  document.querySelector('#start-over').disabled = value;
}
function renderDocuments(documents) {
  const results = document.querySelector('#results'); results.replaceChildren();
  documents.forEach((doc, index) => {
    const article = document.createElement('article'); article.className = 'result-card';
    const top = document.createElement('div'); top.className = 'result-top';
    const label = document.createElement('div'); label.className = 'eyebrow'; label.textContent = index === 0 ? 'PREVIOUS POLICY' : 'CURRENT POLICY';
    const title = document.createElement('h2'); title.textContent = doc.filename;
    const stats = document.createElement('div'); stats.className = 'stats';
    stats.textContent = `${doc.extracted_pages} pages with extracted content · ${doc.character_count.toLocaleString()} characters · ${doc.chunk_count} chunks stored`;
    top.append(label, title, stats);
    const pages = document.createElement('div'); pages.className = 'pages';
    const groups = new Map();
    doc.structures.forEach(item => { const key = item.page_number ?? 'Unknown'; if (!groups.has(key)) groups.set(key, []); groups.get(key).push(item); });
    groups.forEach((items, page) => {
      const details = document.createElement('details'); details.open = pages.children.length === 0;
      const summary = document.createElement('summary'); summary.textContent = `Original page ${page}`;
      details.append(summary);
      items.forEach(item => renderPolicyContent(details, item.text, item.table_rows));
      pages.append(details);
    });
    article.append(top, pages); results.append(article);
  });
  document.querySelector('#result-view').hidden = false;
  document.querySelector('#step-upload').classList.remove('current'); document.querySelector('#step-result').classList.add('current');
}
async function ingestPair() {
  if (busy || !files.every(Boolean)) return;
  invalidateIngestion();
  document.querySelector('#retry').hidden = true;
  document.querySelector('#ingestion-status').textContent = 'Preparing both policies. Analysis will unlock after storage is verified.';
  const error = document.querySelector('#error'); error.hidden = true;
  const body = new FormData(); body.append('document_1', files[0]); body.append('document_2', files[1]);
  setBusy(true);
  try {
    const response = await fetch('/api/documents', {method: 'POST', body});
    const data = await response.json();
    if (!response.ok) throw new Error(typeof data.detail === 'string' ? data.detail : 'Upload failed. Please check both PDFs and try again.');
    if (data.status !== 'INGESTED' || data.documents?.length !== 2 || !data.upload_id || data.ingestion?.verified !== true) throw new Error('Document storage was not verified. Analysis remains locked.');
    renderDocuments(data.documents);
    ingestedUploadId = data.upload_id;
    document.querySelector('#ingestion-status').textContent = 'Both policies are stored and verified. Ready for analysis.';
  } catch (failure) {
    error.textContent = failure.message + ' No automatic retry was sent. If the connection failed, documents may already have reached the database.';
    error.hidden = false;
    document.querySelector('#retry').hidden = false;
    document.querySelector('#ingestion-status').textContent = 'Preparation could not be confirmed. Analysis is locked.';
  }
  finally { setBusy(false); }
}
document.querySelector('#upload-form').onsubmit = event => event.preventDefault();
document.querySelector('#retry').onclick = ingestPair;
let activeAnalysisId = null;
let viewGeneration = 0;
const analysisPanel = document.createElement('section');
analysisPanel.id = 'analysis-report';
document.querySelector('#result-view').prepend(analysisPanel);
function textNode(tag, text, parent, className='') {
  const item=document.createElement(tag); item.textContent=text; item.className=className; parent.append(item); return item;
}
function readPolicyRows(text) {
  const records=[];let row=[],cell='',quoted=false;
  const content=text.replace(/\r\n?/g,'\n');
  for(let i=0;i<content.length;i++){
    const char=content[i];
    if(char==='"' && (quoted || cell==='')){
      if(quoted && content[i+1]==='"'){cell+='"';i++;}else quoted=!quoted;
    }else if(char==='|' && !quoted){row.push(cell);cell='';}
    else if(char==='\n' && !quoted){row.push(cell);records.push(row);row=[];cell='';}
    else cell+=char;
  }
  if(cell || row.length){row.push(cell);records.push(row);}
  return records;
}
function renderTable(parent, headers, rows, comparison=false) {
  const wrap=document.createElement('div');wrap.className='policy-table-wrap';
  const table=document.createElement('table');table.className=comparison?'policy-table comparison-table':'policy-table';
  const head=document.createElement('thead'),tr=document.createElement('tr');
  headers.forEach(value=>{const th=textNode('th',String(value).replace(/_/g,' '),tr);th.scope='col';});head.append(tr);table.append(head);
  const body=document.createElement('tbody');
  rows.forEach(values=>{const row=document.createElement('tr');values.forEach(value=>textNode('td',value??'',row));body.append(row);});
  table.append(body);wrap.append(table);parent.append(wrap);
}
function renderPolicyContent(parent, text, tableRows=null) {
  if(tableRows?.length){renderTable(parent,tableRows[0],tableRows.slice(1));return;}
  const records=readPolicyRows(text);let pending=[];
  function flush(){
    if(pending.length>1)renderTable(parent,pending[0],pending.slice(1));
    else if(pending.length)textNode('p',pending[0].join(' — '),parent,'policy-prose');
    pending=[];
  }
  records.forEach(row=>{
    if(row.length>1){pending.push(row);return;}
    flush();const line=row[0].trim();if(!line)return;
    textNode(/^\d+\.\s/.test(line)?'h4':'p',line,parent,'policy-prose');
  });flush();
}
function sourceHeading(parent, id, filename, pages, section='') {
  const summary=document.createElement('summary');summary.className='source-heading';
  textNode('span',filename,summary,'source-filename');
  textNode('span',`Page ${pages.join(', ')}${section ? ' / '+section : ''}`,summary,'source-location');
  textNode('small',`Reference: ${id}`,summary,'source-reference');parent.append(summary);
}
function formatMoney(value){const n=Number(value);return (n===0?0:n).toLocaleString('en-IN',{style:'currency',currency:'INR'});}
async function api(path,body) {
  const response=await fetch(path,body?{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}:{});
  const data=await response.json();
  if(!response.ok) throw new Error(typeof data.detail==='string'?data.detail:'The request could not complete.');
  return data;
}
function showReport(report) {
  analysisPanel.replaceChildren();
  textNode('div','YOUR POLICY INVESTIGATION',analysisPanel,'eyebrow');
  textNode('h2',report.outcome,analysisPanel,'outcome');
  const numbers=document.createElement('div');numbers.className='metrics';analysisPanel.append(numbers);
  const money=formatMoney;
  [['Previous premium',report.policies[0].premium],['Current premium',report.policies[1].premium],['Premium difference',report.difference]].forEach(([label,value])=>{
    const card=document.createElement('div');textNode('small',label,card);textNode('strong',money(value),card);numbers.append(card);
  });
  textNode('p',`Change: ${report.percentage_change ?? 'not available'}%`,analysisPanel);
  textNode('h3','What changed',analysisPanel);
  renderTable(analysisPanel,['Premium component','Previous policy','Current policy','Effect on premium'],
    report.factors.map(f=>[f.factor,money(f.previous),money(f.current),money(f.premium_effect)]),true);
  textNode('h3','Evidence-based explanation',analysisPanel);
  const explanation=document.createElement('p');explanation.className='explanation';
  report.explanation.split(/(\[document_[12]-S\d+\])/g).forEach(part=>{
    if(/^\[document_[12]-S\d+\]$/.test(part)){
      const link=document.createElement('a');link.textContent=part;link.href='#source-'+part.slice(1,-1);
      link.onclick=event=>{event.preventDefault();const target=document.getElementById('source-'+part.slice(1,-1));if(target){target.parentElement.open=true;target.open=true;target.scrollIntoView({behavior:'smooth',block:'center'});}};explanation.append(link);
    }else explanation.append(document.createTextNode(part));
  });analysisPanel.append(explanation);
  textNode('h3','Items requiring investigation',analysisPanel);
  if(report.missing_information.length)report.missing_information.forEach(g=>textNode('p',g,analysisPanel,'finding'));
  else textNode('p','No unexplained differences were detected under the supplied sample rules.',analysisPanel);
  const sources=document.createElement('details');textNode('summary','Policy evidence and source references',sources);
  report.sources.forEach(s=>{const d=document.createElement('details');d.id='source-'+s.id;sourceHeading(d,s.id,s.filename,s.pages,s.section);renderPolicyContent(d,s.excerpt);sources.append(d)});analysisPanel.append(sources);
  textNode('p','Calculated from your uploaded schedules. No external rules or insurer records were consulted.',analysisPanel,'result-note');
  const chat=document.createElement('div');chat.className='chat-panel';analysisPanel.append(chat);
  textNode('h3','Discuss this policy pair',chat);textNode('p','Ask about the evidence, premium changes or unresolved questions in these two documents.',chat);
  const messages=document.createElement('div');messages.setAttribute('aria-live','polite');chat.append(messages);
  const form=document.createElement('form');form.className='chat-form';
  const input=document.createElement('textarea');input.maxLength=1500;input.required=true;input.placeholder='Why did my premium increase?';input.setAttribute('aria-label','Question about these policies');
  const send=document.createElement('button');send.textContent='Send';send.className='primary';form.append(input,send);chat.append(form);
  form.onsubmit=async event=>{
    event.preventDefault();const question=input.value.trim();if(!question||send.disabled)return;
    const generation=viewGeneration,id=activeAnalysisId;
    textNode('p',question,messages,'chat-user');const pending=textNode('p','Waiting for LLM...',messages,'chat-answer');send.disabled=true;input.disabled=true;
    try{const data=await api('/api/chat',{analysis_id:id,message:question});if(generation!==viewGeneration)return;pending.textContent=data.answer;input.value='';
      const refs=document.createElement('details');textNode('summary','Retrieved evidence',refs);data.sources.forEach(s=>{const d=document.createElement('details');sourceHeading(d,s.source,s.filename,s.pages);renderPolicyContent(d,s.text);refs.append(d);});messages.append(refs);
    }catch(error){pending.textContent=error.message;}finally{send.disabled=false;input.disabled=false;}
  };
}
submit.onclick = async () => {
  if(busy||!ingestedUploadId)return;
  const note=document.querySelector('#analysis-note');note.hidden=false;
  setBusy(true);document.querySelector('#progress').hidden=true;
  try{
    note.textContent='Collecting policy evidence...';
    let job=await api('/api/analysis',{upload_id:ingestedUploadId});activeAnalysisId=job.analysis_id;
    while(job.status==='RUNNING'){
      note.textContent=job.stage;
      await new Promise(resolve=>setTimeout(resolve,1200));
      job=await api('/api/analysis/'+encodeURIComponent(activeAnalysisId));
    }
    if(job.status!=='COMPLETE')throw new Error(job.error||'Analysis failed.');
    showReport(job.report);note.textContent='Analysis complete. Explore your report and ask follow-up questions below.';
    analysisPanel.scrollIntoView({behavior:'smooth',block:'start'});
  }catch(error){note.textContent=error.message+' Click Analyse policies to retry.';}
  finally{setBusy(false);}
};
document.querySelector('#start-over').onclick = () => {
  files.fill(null); document.querySelector('#upload-form').reset();
  cards.forEach(card => { card.querySelector('.selected').hidden = true; card.querySelector('.slot-error').textContent = ''; });
  document.querySelector('#results').replaceChildren(); document.querySelector('#error').hidden = true;
  document.querySelector('#result-view').hidden = true; document.querySelector('#upload-view').hidden = false;
  document.querySelector('#step-result').classList.remove('current'); document.querySelector('#step-upload').classList.add('current');
  setBusy(false);
  invalidateIngestion(); document.querySelector('#retry').hidden = true;
};
