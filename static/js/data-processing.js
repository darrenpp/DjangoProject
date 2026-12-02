(() => {
  'use strict';
  const stages = [
    {title:'Capture the original',description:'Receive the source and assign it to the correct regulator. Preserve the original file and its row or submission reference.',input:'Workbook, scanned paper file or online submission.',output:'Traceable source evidence with an office and intake reference.',before:'Example Person | PAU | PG 0000',after:'Original source retained\nOffice: Nursing Council',control:'Source claims remain unverified until reviewed.',status:'RECEIVED'},
    {title:'Stage the source fields',description:'Map names, identifiers, qualifications and institutions into structured fields. Keep ambiguous values in the review area.',input:'Original columns or captured form fields.',output:'Structured source rows with their original values preserved.',before:'Name | School | Midwife no.',after:'full_name\ninstitution_name\nregistration_no',control:'Staging does not create an approved practitioner or licence.',status:'STAGED'},
    {title:'Cleanse and standardise',description:'Trim spaces and use established aliases for institutions and categories. Preserve the source spelling for the audit trail.',input:'Inconsistent spelling, spacing and source formats.',output:'Consistent labels with the original value still available.',before:'  PAU  \npg 0000',after:'Pacific Adventist University\nPG 0000',control:'No missing facts are invented. Ambiguous dates stay unclassified.',status:'STANDARDISED'},
    {title:'Validate the evidence',description:'Check required fields, identifier formats, dates and supporting documents. Missing evidence is returned for follow-up.',input:'Structured source values and supporting evidence.',output:'Validation findings and an actionable review checklist.',before:'Province: blank\nDate: meaning unknown',after:'Province: follow-up required\nDate: retained, unclassified',control:'A blank location is not filled from a school or employer name.',status:'CHECK REQUIRED'},
    {title:'Reconcile the identity',description:'Compare identifiers and names with existing records. A similar name is a candidate reference, not a confirmed identity link.',input:'Source identity plus candidate matches in this office.',output:'Documented identity decision or unresolved match evidence.',before:'Same name\nDifferent identifiers',after:'Potential match retained\nOfficer reconciliation required',control:'No automatic merge from name alone; historical renewals remain separate.',status:'MATCH REVIEW'},
    {title:'Authorised officer review',description:'The responsible office checks source evidence, resolves discrepancies and records the decision. Data review and licence approval remain distinct.',input:'Source records, validation issues and match evidence.',output:'Recorded review outcome or request for further evidence.',before:'Source review: pending',after:'Review decision recorded\nLicence decision: separate',control:'Only authorised staff can carry out the official review and approval workflow.',status:'OFFICER REVIEW'},
    {title:'Update the registry',description:'Apply the permitted, verified change to an existing record or create the appropriate record through its official workflow.',input:'Reviewed evidence and an authorised update.',output:'Traceable registry change with the appropriate record reference.',before:'Source row held for review',after:'Controlled record update\nSource reference preserved',control:'Importing a cohort does not prove current practice status or issue a licence.',status:'CONTROLLED UPDATE'},
    {title:'Publish scoped analytics',description:'Refresh graphs, reports and quality checks. Separate registry entries, historical activity and review source rows so totals remain meaningful.',input:'Office-scoped registry, activity and quality datasets.',output:'Timestamped graphs, source coverage and management reports.',before:'Registry | Activity | Review',after:'Separate metrics\nClear source and extraction date',control:'These datasets overlap. Do not add them together or treat them as a verified national workforce census.',status:'REPORT READY'}
  ];
  function initialise(root) {
    if (root.dataset.initialised) return;
    root.dataset.initialised = 'true';
    const scope = root.dataset.scope === 'medical' ? 'medical' : 'nursing';
    const office = scope === 'medical' ? 'Medical Board' : 'Nursing Council';
    let index = 0, source = 'workbook', timer = null, playing = false, delay = 3200;
    const find = selector => root.querySelector(selector);
    const write = (selector, text) => {const element = find(selector); if (element) element.textContent = text;};
    const sources = {workbook:['▤','Source workbook','Original values preserved'],paper:['▧','Scanned paper file','Source image and intake reference'],portal:['▣','Online submission','Applicant-provided information']};
    function pause() {playing=false;clearTimeout(timer);timer=null;root.classList.remove('is-playing');write('[data-flow-play]','▶ Play journey');find('[data-flow-play]').setAttribute('aria-pressed','false');}
    function show(next) {
      index = Math.max(0, Math.min(7, next)); const stage = stages[index];
      root.querySelectorAll('[data-stage]').forEach(node => {
        const n = Number(node.dataset.stage); node.classList.toggle('is-active',n===index); node.classList.toggle('is-visited',n<index);
        if(n===index)node.setAttribute('aria-current','step');else node.removeAttribute('aria-current');
      });
      write('[data-stage-title]',stage.title);write('[data-stage-description]',stage.description);
      write('[data-stage-input]',stage.input);write('[data-stage-output]',stage.output);
      let before = stage.before, after = stage.after;
      if(scope==='medical') {before=before.replace('PAU','Medical Board source').replace('PG 0000','MB-EXAMPLE').replace('pg 0000','mb-example');after=after.replace('Nursing Council','Medical Board').replace('Pacific Adventist University','Original institution standardised').replace('PG 0000','MB-EXAMPLE');}
      if(index===0 && source==='paper') {before='Paper intake\nFictional example file';after='Scanned source retained\nOffice: '+office;}
      if(index===0 && source==='portal') {before='Online form\nApplicant-provided details';after='Submission reference retained\nOffice: '+office;}
      write('[data-example-before]',before);write('[data-example-after]',after);write('[data-stage-control]',stage.control);
      write('[data-stage-number]',String(index+1).padStart(2,'0')+' / 08');write('[data-flow-progress]','Stage '+(index+1)+' of 8');
      find('[data-flow-progress-bar]').style.width=((index+1)/8*100)+'%';
      find('[data-flow-hold]').hidden=!(index>=3 && index<=5);
      write('[data-record-status]',stage.status);
      write('[data-record-icon]',sources[source][0]);write('[data-record-title]',sources[source][1]);write('[data-record-subtitle]',sources[source][2]);
    }
    function tick() {timer=setTimeout(()=>{if(!playing)return;if(index===7){pause();return;}show(index+1);tick();},delay);}
    find('[data-flow-play]').addEventListener('click',()=>{if(playing){pause();return;}if(index===7)show(0);playing=true;root.classList.add('is-playing');write('[data-flow-play]','Ⅱ Pause journey');find('[data-flow-play]').setAttribute('aria-pressed','true');tick();});
    find('[data-flow-reset]').addEventListener('click',()=>{pause();show(0);});
    find('[data-flow-speed]').addEventListener('change',event=>{delay=Number(event.target.value);if(playing){clearTimeout(timer);tick();}});
    root.querySelectorAll('[data-stage]').forEach(node=>node.addEventListener('click',()=>{pause();show(Number(node.dataset.stage));}));
    root.querySelectorAll('[data-source]').forEach(button=>button.addEventListener('click',()=>{source=button.dataset.source;root.querySelectorAll('[data-source]').forEach(item=>item.setAttribute('aria-pressed',String(item===button)));pause();show(0);}));
    document.addEventListener('visibilitychange',()=>{if(document.hidden)pause();});
    function renderMetrics(data) {
      if(data.scope!==scope)throw new Error('Scope mismatch');
      root.querySelectorAll('[data-metric]').forEach(element=>{const value=data[element.dataset.metric];element.textContent=Number.isFinite(value)?value.toLocaleString():'—';});
      const date=new Date(data.extracted_at);
      write('[data-flow-freshness]','Live snapshot · '+(Number.isNaN(date.getTime())?'time unavailable':date.toLocaleString('en-GB',{timeZone:'Pacific/Port_Moresby',day:'2-digit',month:'short',hour:'2-digit',minute:'2-digit'}))+' PNG time');
    }
    async function refresh() {
      const button=find('[data-flow-refresh]');button.disabled=true;
      write('[data-flow-freshness]','Loading scoped totals…');
      try {const response=await fetch('/dashboard/data-processing/metrics/?scope='+encodeURIComponent(scope),{credentials:'same-origin',headers:{'Accept':'application/json'}});if(!response.ok || !response.headers.get('content-type')?.includes('application/json'))throw new Error('Unavailable');renderMetrics(await response.json());}
      catch {write('[data-flow-freshness]','Live totals unavailable · walkthrough still works');}
      finally {button.disabled=false;}
    }
    find('[data-flow-refresh]').addEventListener('click',refresh);
    const initial=document.getElementById('processing-initial-metrics');
    if(initial){try{renderMetrics(JSON.parse(initial.textContent));}catch{refresh();}}else{refresh();}
    const observer = new MutationObserver(()=>{if(!root.isConnected){pause();observer.disconnect();}});observer.observe(document.body,{childList:true,subtree:true});
    write('[data-flow-office]',office);show(0);
  }
  function boot(){document.querySelectorAll('[data-processing-flow]').forEach(initialise);}
  if(document.readyState==='loading')document.addEventListener('DOMContentLoaded',boot,{once:true});else boot();
})();
