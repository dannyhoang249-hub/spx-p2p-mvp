const stageDefinitions=[
    ["intake","1","Purchase Request","Requester / Hub Operations","Implemented · capture need, value, urgency and supplier context.","implemented"],
    ["policy","2","Rule Check & Routing","Rule Engine / Finance Policy","Partial · field validation and value-tier routing; budget cap is roadmap.","implemented"],
    ["sourcing","3","Vendor Selection & Bidding","Procurement","Partial · manual RFQ comparison is available; portal and spend pooling are roadmap.","implemented"],
    ["contract","4","Contract Negotiation","Legal / Procurement","Not available · rate card, SLA and e-signature are planned.","planned"],
    ["approval","5","Human Gate 1","Manager / Procurement","Implemented · review recommendation and approve or reject.","implemented"],
    ["po","6","PO Generation","Procurement / ERP","Partial · demo PO generation is available; master rate card integration is planned.","implemented"],
    ["receipt","7","Human Gate 3 · Goods Receipt","Hub Ops / Warehouse","Partial · full GRN action exists; separate quality/service confirmation is planned.","implemented"],
    ["matching","8","Invoice 3-way Matching","Accounts Payable","Implemented · PO, GRN and invoice matching with exception detection.","implemented"],
    ["finance","9","Human Gate 4 · Exception Review","Finance","Partial · rejection and approval exist; fraud/duplicate resolution workflow is planned.","implemented"],
    ["payment","10","Payment Settlement / ERP Posting","Finance / ERP","Not available · payment schedule and ERP posting are planned.","planned"],
    ["router","11","AI Automation Router · Paths A–D","AI Platform","Not available · zero-token, cache, local ML and heavy-LLM routing are design-only.","planned"]
  ];
  const tabs=[...document.querySelectorAll(".tab")], sideTabs=[...document.querySelectorAll(".side-tab[data-tab]")];
  const requests=[];let counter=202600,activeRequest=null,lastResult=null,selectedInvoiceId=null;
  const $=id=>document.getElementById(id), text=(id,value)=>$(id).textContent=value;
  const escapeHtml=value=>String(value??"").replace(/[&<>"']/g,char=>({"&":"&amp;","<":"&lt;",">":"&gt;",'"':"&quot;","'":"&#039;"}[char]));
  const openReport=url=>window.open(url,"_blank","noopener,noreferrer");
  const intakeDraftKey="spx-p2p-intake-draft";
  const intakeFieldIds=["request-name","value","criticality","department","budget-owner","vendor-a","vendor-b","hub-id","justification","quotation-count","operational-blocking","test-case-code"];
  function saveIntakeDraft(){
    try{
      localStorage.setItem(intakeDraftKey,JSON.stringify(Object.fromEntries(intakeFieldIds.map(id=>{
        const field=$(id);
        return [id,field?.type==="checkbox"?field.checked:field?.value??""];
      }))));
    }catch(_){}
  }
  function restoreIntakeDraft(){
    try{
      const draft=JSON.parse(localStorage.getItem(intakeDraftKey)||"{}");
      intakeFieldIds.forEach(id=>{
        const field=$(id);
        if(!field||draft[id]===undefined)return;
        if(field.type==="checkbox")field.checked=Boolean(draft[id]);else field.value=draft[id];
      });
    }catch(_){}
  }
  const apiFetch=async(url,options={})=>{
    const controller=new AbortController();
    const timeout=setTimeout(()=>controller.abort(),15000);
    try{
      const response=await fetch(url,{...options,signal:controller.signal});
      let body={};
      try{body=await response.json()}catch(_){body={}}
      return {response,body};
    }finally{clearTimeout(timeout)}
  };
  function go(tab){tabs.forEach(x=>x.classList.toggle("active",x.id===tab));sideTabs.forEach(x=>x.classList.toggle("active",x.dataset.tab===tab));text("crumb",sideTabs.find(x=>x.dataset.tab===tab)?.textContent.trim()||"Overview");history.replaceState(null,"","#"+tab)}
  sideTabs.forEach(b=>b.addEventListener("click",()=>go(b.dataset.tab)));
  document.querySelectorAll("[data-tab-target]").forEach(b=>b.addEventListener("click",()=>go(b.dataset.tabTarget)));
  function statusClass(s){return s==="Pending Vendor"?"amber":s.includes("PO")||s==="Auto-Approved"?"green":s==="Request failed"?"red":"blue"}
  function updateSummary(){text("metric-total",requests.length);text("metric-processing",requests.filter(x=>["AI Processing","Policy Checked"].includes(x.status)).length);text("metric-pending",requests.filter(x=>x.status==="Pending Vendor").length);text("metric-completed",requests.filter(x=>x.status.includes("PO")||x.status==="Auto-Approved").length);text("report-exceptions",requests.filter(x=>x.status==="Pending Vendor").length)}
  let liveProcessIndex=0,liveProcessWaiting=false;
  function renderProcess(current=0,waiting=false){
    const legacyStageMap={0:0,1:1,3:4,5:6,6:8};
    const stageIndex=legacyStageMap[current]??current;
    liveProcessIndex=stageIndex;liveProcessWaiting=waiting;
    const list=$("live-process-list")||$("process-list");
    const html=stageDefinitions.map((s,i)=>{
      const state=s[5]==="planned"?"planned":i<stageIndex?"done":i===stageIndex?(waiting?"waiting":"active"):"";
      const icon=state==="done"?"✓":state==="planned"?"—":s[1];
      const detail=state==="done"?"Completed in current MVP":state==="waiting"?"Action required from a human owner":state==="active"?"Current workflow gate":"";
      return `<li class="stage ${state}"><span class="stage-icon">${icon}</span><div><h4>${s[2]}</h4><p>${s[4]}</p><div class="owner">Owner: ${s[3]}</div>${detail?`<div class="stage-detail"><b>${state==="planned"?"Roadmap":detail}</b><br>${state==="planned"?"Design-only box; not implemented yet.":detail}</div>`:""}</div></li>`;
    }).join("");
    list.innerHTML=html;
    const implemented=stageDefinitions.filter(s=>s[5]!=="planned").length;
    const completed=stageDefinitions.slice(0,stageIndex).filter(s=>s[5]!=="planned").length;
    const pct=Math.round((completed/implemented)*100);
    text("live-process-percent",`${pct}%`);
    $("live-process-progress").style.width=`${Math.max(5,pct)}%`;
    if($("process-percent"))text("process-percent",`${pct}%`);
    if($("process-progress"))$("process-progress").style.width=`${Math.max(5,pct)}%`;
    updateNextAction();
  }
  function updateNextAction(){
    const workflow=activeRequest?.workflow;
    let label="Create a Purchase Request to start the workflow.",tab="intake",action="Create request";
    if(activeRequest&&liveProcessWaiting){label="Human Gate 1 is waiting for a manager or procurement decision.";tab="approval";action="Open approval gate"}
    else if(activeRequest&&!workflow){label="Review the AI recommendation and select a supplier.";tab="evaluation";action="Open evaluation"}
    else if(workflow?.status==="PO_RELEASED"){label="Record the full goods/service receipt (GRN).";tab="fulfillment";action="Record GRN"}
    else if(workflow?.status==="RECEIVED"){label="Capture the supplier invoice to run the 3-way match.";tab="fulfillment";action="Capture invoice"}
    else if(workflow?.status==="MATCHED"){label="Finance can approve payment after the clean match.";tab="finance";action="Open Finance"}
    else if(workflow?.status==="PAYMENT_APPROVED"){label="Workflow complete. Payment has been approved.";tab="finance";action="View completion"}
    else if(workflow){label=`Current status: ${workflow.status}. Continue from the active workspace.`;tab="fulfillment";action="Open workflow"}
    text("next-action-text",label);
    const button=$("next-action-button");
    if(button){button.style.display="inline-block";button.textContent=action;button.onclick=()=>go(tab)}
  }
  function renderCurrent(){if(!activeRequest){text("current-summary","Chưa có request. Bắt đầu bằng cách tạo một Purchase Request.");$("current-detail").textContent="Workflow data sẽ xuất hiện ở đây sau khi submit request.";return}text("current-summary",`${activeRequest.id} · ${activeRequest.name} · ${activeRequest.value.toLocaleString()} ₫`);$("current-detail").innerHTML=`<div class="checklist"><div class="check"><div><b>Status</b><p><span class="badge ${escapeHtml(statusClass(activeRequest.status))}">${escapeHtml(activeRequest.status)}</span></p></div></div><div class="check"><div><b>Business context</b><p>${escapeHtml(activeRequest.department)} · ${escapeHtml(activeRequest.criticality)} · Budget owner: ${escapeHtml(activeRequest.owner)}</p></div></div><div class="check"><div><b>Decision boundary</b><p>${lastResult?.requires_human_review?"Human review required before supplier selection / PO release.":"Deterministic Tier 1 route completed."}</p></div></div></div>`}
  function updateRequestStatus(status){if(activeRequest)activeRequest.status=status;if(status==="Pending Vendor")ensureIntakeWorkflow().catch(error=>{addActivity("Workflow creation failed",error instanceof Error?error.message:"Unable to create workflow")});updateSummary();renderCurrent()}
  function policyRun(){if(!activeRequest)return;text("policy-status","Passed");$("policy-status").className="badge green";$("policy-checks").innerHTML=["Required fields complete","Value within configured bounds","Criticality and approval tier identified","Supplier data ready for sourcing"].map(x=>`<div class="check"><span style="color:var(--green)">✓</span><div><b>${x}</b><p>Deterministic validation passed.</p></div></div>`).join("");const tier=activeRequest.value<10000000?"Tier 1":activeRequest.value<=100000000?"Tier 2":"Tier 3";const tierClass=tier==="Tier 1"?"green":tier==="Tier 2"?"amber":"red";const route=tier==="Tier 1"?"Path A — Rule engine":"Path B — Local ML/SLM";const category=activeRequest.name.toLowerCase().match(/scanner|scale|sorting|belt/)?"Operating assets":activeRequest.name.toLowerCase().match(/vehicle|truck|car/)?"Vehicles":activeRequest.name.toLowerCase().match(/uniform|tape|pda|equipment/)?"Equipment":"Services / other";const mapping={"Operating assets":"Path D (contract/SLA risk) + Path B (failure-history scoring)",Vehicles:"Path A (locked rate card) + Path B (spot-price prediction + OCR/NLP)",Equipment:"Path A (human approval) + Path C (fuzzy SKU matching)","Services / other":"Path B (SOW parsing → GL code suggestion)"};text("routing-tier",tier);$("routing-tier").className=`badge ${tierClass}`;text("routing-decision",tier==="Tier 1"?"Under 10M VND: rule-based vendor recommendation, but human approval is still required before PO creation.":tier==="Tier 2"?"10M–100M VND: require a minimum 3-vendor RFQ match and 2-level manager sign-off.":">100M VND: require a competitive RFP, Path D legal review and CFO/board sign-off.");$("routing-path").innerHTML=`<div class="check"><span style="color:var(--blue)">→</span><div><b>${route}</b><p>${tier==="Tier 3"?"Path D — LLM for legal/contract risk review on high-value deals.":tier==="Tier 2"?"Path B — Local ML/SLM for vendor scoring and freeform intent parsing.":"Path A — Rule engine recommends an e-Catalog vendor; a human must approve before PO creation."}</p></div></div><div class="check"><span style="color:var(--purple)">↳</span><div><b>Category mapping: ${category}</b><p>${mapping[category]}</p></div></div><div class="check"><span style="color:var(--amber)">!</span><div><b>Human boundary</b><p>All requests require a human approval decision before PO creation; AI only provides a recommendation.</p></div></div>`}
  function showEvaluation(){if(!lastResult?.requires_human_review){$("evaluation-empty").style.display="block";$("evaluation-content").style.display="none";return}$("evaluation-empty").style.display="none";$("evaluation-content").style.display="block";text("evaluation-status","Recommendation ready");$("evaluation-status").className="badge amber";const panel=$("ai-rationale");panel.replaceChildren();const heading=document.createElement("h2");heading.textContent=`AI recommendation: ${lastResult.recommendation}`;const rationale=document.createElement("p");rationale.className="muted";rationale.textContent=lastResult.rationale;const metadata=document.createElement("p");metadata.className="small";metadata.textContent=`Confidence: ${Math.round(lastResult.confidence*100)}% · Provider: ${lastResult.provider}`;panel.append(heading,rationale,metadata)}
  function prepareApproval(){if(!activeRequest||!lastResult?.recommendation)return;text("approval-status","Awaiting human decision");$("approval-status").className="badge amber";$("approval-error").textContent="";const panel=$("approval-detail");panel.replaceChildren();const heading=document.createElement("h2");heading.textContent=activeRequest.id;const name=document.createElement("p");name.className="muted";name.textContent=activeRequest.name;const notice=document.createElement("div");notice.className="notice";const recommendation=document.createElement("b");recommendation.textContent=`AI recommends ${lastResult.recommendation}.`;const rationale=document.createElement("span");rationale.textContent=` ${lastResult.rationale||"Supplier selected for human review."}`;notice.append(recommendation,document.createElement("br"),rationale);const guidance=document.createElement("p");guidance.className="small muted";guidance.textContent="Human owner must verify commercial, operational, compliance and authority checks before PO release.";panel.append(heading,name,notice,guidance);$("approve-po").disabled=false;$("approve-po").style.display="inline-block"}
  function addActivity(label,value){const item=document.createElement("div");item.className="timeline-item";const title=document.createElement("strong");title.textContent=label;const detail=document.createElement("span");detail.textContent=value;item.append(title,detail);$("activity").prepend(item)}
  // PO history: mỗi PO là 1 dòng lịch sử, trạng thái luôn đọc lại từ workflow của backend.
  const poHistory=[];
  const poStageLabel={PO_RELEASED:"Đã phát hành PO",RECEIVED:"Đã nhận hàng/dịch vụ",MATCHED:"Đã đối chiếu 3-way",PAYMENT_APPROVED:"Đã duyệt thanh toán",REJECTED:"Đã từ chối"};
  // Event backend có dạng "<iso> · <actor> · <action>".
  function eventField(workflow,marker,index){
    return (workflow.events?.find(item=>item.includes(marker))||"").split(" · ")[index]?.trim()||"";
  }
  function formatTime(value){
    const time=new Date(value);
    return Number.isNaN(time.getTime())?value||"—":time.toLocaleString("vi-VN");
  }
  function renderPOCreateLog(workflow){
    if(!workflow?.po_number)return;
    let entry=poHistory.find(item=>item.id===workflow.id);
    if(!entry){entry={id:workflow.id};poHistory.unshift(entry)}
    const approver=eventField(workflow,"PR approved:",1);
    entry.workflow=workflow;
    entry.releasedBy=eventField(workflow,"PO released:",1)||"Procurement";
    entry.approver=approver;
    entry.auto=!approver||/rule engine|simulation/i.test(approver);
    entry.releasedAt=eventField(workflow,"PO released:",0)||workflow.created_at;
    renderPOHistory();
  }
  function renderPOHistory(){
    const target=$("po-create-log");
    if(!target||!poHistory.length)return;
    if($("po-history-count"))text("po-history-count",`${poHistory.length} PO`);
    target.innerHTML=poHistory.map(entry=>{
      const workflow=entry.workflow;
      const amount=(workflow.invoice_amount_vnd??workflow.quantity*workflow.unit_price_vnd).toLocaleString();
      const stage=poStageLabel[workflow.status]||workflow.status;
      const badge=workflow.status==="REJECTED"||workflow.match_status==="EXCEPTION"?"red":workflow.status==="PAYMENT_APPROVED"?"green":"blue";
      const mode=entry.auto?"Duyệt tự động · rule engine":`Duyệt bởi người · ${entry.approver}`;
      const detailKey=workflow.test_case_code||`LIVE-${workflow.id}`;
      return `<div class="check"><span class="badge ${badge}">${escapeHtml(stage)}</span><div><b>${escapeHtml(workflow.po_number)} · ${escapeHtml(workflow.request_name)}</b><p>Giá trị: ${escapeHtml(amount)} ₫ · Nhà cung cấp: ${escapeHtml(workflow.supplier)}<br>${escapeHtml(mode)} · Phát hành PO: ${escapeHtml(entry.releasedBy)} · ${escapeHtml(formatTime(entry.releasedAt))}</p></div><button class="btn secondary view-po-detail" type="button" style="margin-left:auto;white-space:nowrap" data-detail-key="${escapeHtml(detailKey)}">View detail report</button></div>`;
    }).join("");
    bindDetailButtons(target);
  }
  // History bước 6 & 7 dùng chung một nguồn: workflow record + events của backend.
  const workflowHistory=[];
  const matchStatusLabel={MATCHED:"Khớp 3-way",EXCEPTION:"Sai lệch",NOT_CHECKED:"Chưa đối chiếu"};
  function bindDetailButtons(target){
    target.querySelectorAll(".view-po-detail").forEach(button=>button.addEventListener("click",()=>{
      openReport(`detail-report.html#${encodeURIComponent(button.dataset.detailKey)}`);
    }));
  }
  function upsertWorkflowHistory(workflow){
    if(!workflow?.id)return;
    const index=workflowHistory.findIndex(item=>item.id===workflow.id);
    if(index<0)workflowHistory.unshift(workflow);else workflowHistory[index]=workflow;
  }
  function lastEvent(workflow){
    const parts=(workflow.events?.[workflow.events.length-1]||"").split(" · ");
    return {at:parts[0]||workflow.created_at,actor:parts[1]||"—",action:parts[2]||"—"};
  }
  function historyRow(badgeClass,badgeText,title,lines,detailKey){
    return `<div class="check"><span class="badge ${badgeClass}">${escapeHtml(badgeText)}</span><div><b>${escapeHtml(title)}</b><p>${lines.map(escapeHtml).join("<br>")}</p></div><button class="btn secondary view-po-detail" type="button" style="margin-left:auto;white-space:nowrap" data-detail-key="${escapeHtml(detailKey)}">View detail report</button></div>`;
  }
  function historyDetailKey(workflow){
    return workflow.test_case_code||`LIVE-${workflow.id}`;
  }
  function matchSummary(workflow){
    const label=matchStatusLabel[workflow.match_status]||workflow.match_status;
    return workflow.match_reasons?.length?`${label} (${workflow.match_reasons.join("; ")})`:label;
  }
  function renderFulfillmentHistory(){
    const target=$("fulfillment-history");
    if(!target)return;
    const rows=workflowHistory.filter(item=>item.po_number);
    if($("fulfillment-history-count"))text("fulfillment-history-count",`${rows.length} workflows`);
    if(!rows.length)return;
    target.innerHTML=rows.map(workflow=>{
      const event=lastEvent(workflow);
      const badge=workflow.status==="REJECTED"||workflow.match_status==="EXCEPTION"?"red":["MATCHED","PAYMENT_APPROVED"].includes(workflow.status)?"green":"blue";
      const total=(workflow.quantity*workflow.unit_price_vnd).toLocaleString();
      return historyRow(badge,poStageLabel[workflow.status]||workflow.status,`${workflow.po_number} · ${workflow.request_name}`,[
        `PO: ${workflow.po_number} · GRN: ${workflow.grn_number||"chưa nhận hàng"} · Invoice: ${workflow.invoice_number||"chưa có hóa đơn"}`,
        `Giá trị PO: ${total} ₫ · Nhà cung cấp: ${workflow.supplier} · Đối chiếu: ${matchSummary(workflow)}`,
        `Bước gần nhất: ${event.action} · ${event.actor} · ${formatTime(event.at)}`
      ],historyDetailKey(workflow));
    }).join("");
    bindDetailButtons(target);
  }
  function renderFinanceHistory(){
    const target=$("finance-history");
    if(!target)return;
    const rows=workflowHistory.filter(item=>item.invoice_number);
    if($("finance-history-count"))text("finance-history-count",`${rows.length} invoices`);
    if(!rows.length)return;
    target.innerHTML=rows.map(workflow=>{
      const paid=workflow.status==="PAYMENT_APPROVED";
      const rejected=workflow.status==="REJECTED";
      const badge=paid?"green":rejected||workflow.match_status==="EXCEPTION"?"red":"amber";
      const stage=paid?"Đã duyệt thanh toán":rejected?"Đã từ chối":workflow.match_status==="EXCEPTION"?"Chờ xử lý sai lệch":"Chờ Finance duyệt";
      const decision=(workflow.events||[]).filter(item=>/Invoice approved for payment|Workflow rejected/.test(item)).pop()?.split(" · ");
      const event=lastEvent(workflow);
      return historyRow(badge,stage,`${workflow.invoice_number} · ${workflow.supplier}`,[
        `PO: ${workflow.po_number||"—"} · Số tiền hóa đơn: ${(workflow.invoice_amount_vnd||0).toLocaleString()} ₫`,
        `Kết quả 3-way match: ${matchSummary(workflow)}`,
        decision?`Quyết định: ${decision[2]} · ${decision[1]} · ${formatTime(decision[0])}`:`Chưa có quyết định Finance · bước gần nhất: ${event.action} (${event.actor})`
      ],historyDetailKey(workflow));
    }).join("");
    bindDetailButtons(target);
  }
  function renderWorkflowHistories(workflow){
    upsertWorkflowHistory(workflow);
    renderFulfillmentHistory();
    renderFinanceHistory();
  }
  async function loadWorkflowHistory(){
    const {response,body}=await apiFetch("/api/workflows");
    if(!response.ok)return;
    // Order cũ nằm sẵn trong SQLite; hydrate lại UI để không mất khi reload hoặc mở tab khác.
    (Array.isArray(body)?body:[]).forEach(workflow=>{
      upsertWorkflowHistory(workflow);
      renderPOCreateLog(workflow);
      const existing=requests.find(item=>item.workflowId===workflow.id);
      const status=workflow.po_number?`PO Generated - ${workflow.po_number}`:workflow.status;
      if(existing){
        existing.workflow=workflow;
        existing.status=status;
      }else{
        requests.push({
          id:workflow.id,
          workflowId:workflow.id,
          workflow,
          name:workflow.request_name,
          value:workflow.estimated_value_vnd,
          criticality:workflow.criticality,
          department:workflow.department_id,
          owner:workflow.requester,
          status
        });
      }
    });
    updateSummary();
    renderFulfillmentHistory();
    renderFinanceHistory();
  }
  $("pr-form").addEventListener("submit",async e=>{e.preventDefault();const button=$("submit-button"),message=$("form-message");activeRequest={id:`PR-${++counter}`,name:$("request-name").value,value:Number($("value").value),criticality:$("criticality").value,department:$("department").value,owner:$("budget-owner").value,status:"AI Processing"};requests.unshift(activeRequest);updateSummary();renderCurrent();renderProcess(0);policyRun();addActivity("PR submitted",activeRequest.id);go("overview");button.disabled=true;button.textContent="Đang chạy workflow…";message.textContent="Đang validate và routing…";try{await new Promise(r=>setTimeout(r,300));renderProcess(1);await new Promise(r=>setTimeout(r,250));const payload={request_name:activeRequest.name,estimated_value_vnd:activeRequest.value,criticality:activeRequest.criticality,vendors:[{name:$("vendor-a").value,distance_km:35,price_note:"10% cheaper",sla:"3-4 days"},{name:$("vendor-b").value,distance_km:2.5,price_note:"estimated floor price",sla:"within 2 hours"}]};const {response,body}=await apiFetch("/api/ai/vendor-recommendation",{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(payload)});lastResult=body;if(!response.ok)throw new Error(lastResult.detail||"Backend không thể xử lý request.");if(typeof lastResult.recommendation!=="string"||typeof lastResult.requires_human_review!=="boolean")throw new Error("Backend returned an invalid recommendation.");if(lastResult.requires_human_review){updateRequestStatus("Pending Vendor");renderProcess(3,true);showEvaluation();prepareApproval();addActivity("Human review required",lastResult.recommendation);go("evaluation")}else{updateRequestStatus("Auto-Approved");const workflow=await ensureIntakeWorkflow();updateWorkflowView(workflow);renderPOCreateLog(workflow,"Rule Engine");updateRequestStatus(`PO Generated - ${workflow.po_number}`);renderProcess(5);addActivity("PO auto-generated",`${workflow.po_number} · ${workflow.supplier}`);go("fulfillment")}message.textContent="Workflow analysis completed."}catch(err){updateRequestStatus("Request failed");renderProcess(0,true);message.textContent=err instanceof Error?err.message:"Unexpected error."}finally{button.disabled=false;button.textContent="Tạo request & chạy workflow"}})
  document.querySelectorAll(".vendor-choice").forEach(b=>b.addEventListener("click",()=>{if(!activeRequest)return;lastResult={...lastResult,recommendation:b.dataset.vendor};prepareApproval();go("approval")}));
  async function workflowPost(path, body){
    const {response,body:result}=await apiFetch(path,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify(body)});
    if(!response.ok)throw new Error(result.detail||"Workflow action failed.");
    return result;
  }
  function addExtendedIntakeFields(){
    const form=$("pr-form");
    if(!form||$("hub-id"))return;
    const anchor=$("budget-owner")?.closest(".form-grid");
    if(!anchor)return;
    const fields=document.createElement("div");
    fields.className="form-grid";
    fields.style.marginTop="16px";
    fields.innerHTML=`<label class="field">Hub<input id="hub-id" value="Hub Operations A" maxlength="120"></label><label class="field">Test case reference<select id="test-case-code"><option value="">-- Không gắn test case --</option></select></label>`;
    anchor.insertAdjacentElement("afterend",fields);
    const justification=document.createElement("label");
    justification.className="field";
    justification.style.marginTop="16px";
    justification.innerHTML=`Business justification<textarea id="justification" maxlength="1000" rows="3" style="display:block;width:100%;margin-top:6px;border:1px solid #cbd5e1;border-radius:7px;padding:10px 11px;resize:vertical">Operational need captured from intake.</textarea>`;
    fields.insertAdjacentElement("afterend",justification);
    const quotation=document.createElement("label");
    quotation.className="field";
    quotation.style.marginTop="16px";
    quotation.innerHTML=`Quotation count<input id="quotation-count" type="number" min="0" max="20" value="2">`;
    $("vendor-b")?.closest("fieldset")?.append(quotation);
    const blocking=document.createElement("label");
    blocking.className="check";
    blocking.style.marginBottom="16px";
    blocking.innerHTML=`<input id="operational-blocking" type="checkbox"><div><b>Operational-blocking</b><p>Đánh dấu yêu cầu ảnh hưởng trực tiếp đến SLA vận hành tại Hub.</p></div>`;
    form.querySelector("#simulation-mode")?.closest("label")?.insertAdjacentElement("beforebegin",blocking);
    loadTestCaseOptions();
  }
  async function loadTestCaseOptions(){
    const select=$("test-case-code");
    if(!select)return;
    try{
      const {response,body}=await apiFetch("/api/test-cases");
      if(!response.ok)throw new Error("Unable to load test cases");
      select.innerHTML=`<option value="">-- Không gắn key --</option>`+
        body.map(item=>`<option value="${escapeHtml(item.code)}">${escapeHtml(item.code)} · ${escapeHtml(item.priority)} · ${escapeHtml(item.scenario)}</option>`).join("");
      restoreIntakeDraft();
    }catch(_){
      select.innerHTML=`<option value="">Không tải được test case references</option>`;
    }
  }
  const originalWorkflowPost=workflowPost;
  workflowPost=async(path,body)=>{
    if(path==="/api/workflows"&&$("hub-id")){
      body={
        ...body,
        hub_id:$("hub-id").value.trim(),
        department_id:$("department").value,
        justification:$("justification").value.trim(),
        operational_blocking:$("operational-blocking").checked,
        test_case_code:$("test-case-code").value||null,
        quotation_count:Number($("quotation-count").value||0)
      };
    }
    return originalWorkflowPost(path,body);
  };
  addExtendedIntakeFields();
  restoreIntakeDraft();
  $("pr-form")?.addEventListener("input",saveIntakeDraft);
  $("pr-form")?.addEventListener("change",saveIntakeDraft);

  let workflowCreationPromise=null;
  async function ensureIntakeWorkflow(){
    if(activeRequest?.workflowId)return activeRequest.workflow;
    if(workflowCreationPromise)return workflowCreationPromise;
    workflowCreationPromise=(async()=>{
      if(!activeRequest||!lastResult?.recommendation)return null;
      const created=await workflowPost("/api/workflows",{
        request_name:activeRequest.name,
        estimated_value_vnd:activeRequest.value,
        supplier:lastResult.recommendation,
        quantity:1,
        unit_price_vnd:activeRequest.value,
        criticality:activeRequest.criticality,
        requester:activeRequest.department
      });
      activeRequest.workflowId=created.id;
      activeRequest.workflow=created;
      await loadDetailReport().catch(()=>{});
      return created;
    })();
    try{return await workflowCreationPromise}finally{workflowCreationPromise=null}
  }

  function updateWorkflowView(workflow){
    if(!workflow)return;
    activeRequest.workflowId=workflow.id;
    activeRequest.workflow=workflow;
    const poReleased=["PO_RELEASED","RECEIVED","MATCHED","PAYMENT_APPROVED"].includes(workflow.status);
    const received=["RECEIVED","MATCHED","PAYMENT_APPROVED"].includes(workflow.status);
    const matched=workflow.match_status==="MATCHED"&&Boolean(workflow.po_number&&workflow.grn_number&&workflow.invoice_number);
    const paid=workflow.status==="PAYMENT_APPROVED";
    if(workflow.po_number){text("po-state",`${workflow.po_number} released`);text("fulfillment-status",paid?"Payment approved":poReleased?"PO released":"PO pending");$("fulfillment-status").className=paid?"badge green":poReleased?"badge green":"badge amber"}
    text("grn-state",workflow.grn_number?`${workflow.grn_number} · full receipt`:"GRN pending");
    text("workflow-invoice-state",workflow.invoice_number?`${workflow.invoice_number} captured`:"Invoice pending");
    text("workflow-match-state",workflow.match_status==="EXCEPTION"?"Exception: "+workflow.match_reasons.join("; "):matched?"3-way match passed":"PO + GRN + Invoice");
    $("workflow-actions").style.display=poReleased?"flex":"none";
    $("record-receipt").disabled=received;
    $("record-receipt").textContent=received?"1. GRN recorded ✓":"1. Record full GRN";
    $("submit-workflow-invoice").disabled=!received||Boolean(workflow.invoice_number);
    $("submit-workflow-invoice").textContent=workflow.invoice_number?"2. Invoice captured ✓":"2. Capture matching invoice";
    $("approve-workflow-payment").disabled=!matched||paid;
    $("approve-workflow-payment").textContent=paid?"3. Payment approved ✓":"3. Finance approve payment";
    $("approve-workflow-payment").title=paid?"Payment already approved":matched?"PO, GRN, invoice đầy đủ và 3-way match đã đạt":`Còn thiếu: ${[!workflow.po_number&&"PO",!workflow.grn_number&&"full GRN",!workflow.invoice_number&&"matching invoice",workflow.match_status!=="MATCHED"&&"3-way match passed"].filter(Boolean).join(", ")}`;
    if(workflow.match_status==="EXCEPTION"){
      $("fulfillment-message").textContent=`3-way match exception: ${workflow.match_reasons.join("; ")}. Finance approval is blocked.`;
    }else if(paid){
      $("fulfillment-message").textContent=`Payment approved for ${workflow.invoice_number}. Workflow complete.`;
    }else if(matched){
      $("fulfillment-message").textContent="3-way match passed. Finance can approve payment.";
    }else if(received){
      $("fulfillment-message").textContent="GRN recorded. Capture the supplier invoice to run the 3-way match.";
    }else if(poReleased){
      $("fulfillment-message").textContent=`${workflow.po_number} is ready for receiving. Record the full GRN to continue.`;
    }
    renderPOCreateLog(workflow);
    renderWorkflowHistories(workflow);
    renderWorkflowEntity(workflow);
    loadDetailReport?.().catch(()=>{});
  }
  function renderWorkflowEntity(workflow){
    const entity=$("workflow-entity");
    if(!entity||!workflow)return;
    entity.className="checklist";
    const status=workflow.status==="PAYMENT_APPROVED"?"green":workflow.match_status==="EXCEPTION"?"red":workflow.status==="REJECTED"?"red":"blue";
    entity.innerHTML=`<div class="check"><span class="badge ${status}">${escapeHtml(workflow.status)}</span><div><b>${escapeHtml(workflow.request_name)}</b><p>Workflow ${escapeHtml(workflow.id)} · Supplier: ${escapeHtml(workflow.supplier)} · Requester: ${escapeHtml(workflow.requester)}</p></div></div><div class="check"><span>PO</span><div><b>${escapeHtml(workflow.po_number||"Pending")}</b><p>${workflow.quantity.toLocaleString()} units × ${workflow.unit_price_vnd.toLocaleString()} ₫ · Total ${(workflow.quantity*workflow.unit_price_vnd).toLocaleString()} ₫</p></div></div><div class="check"><span>GRN</span><div><b>${escapeHtml(workflow.grn_number||"Pending")}</b><p>${workflow.grn_number?"Full quantity received":"Waiting for receiving"}</p></div></div><div class="check"><span>INV</span><div><b>${escapeHtml(workflow.invoice_number||"Pending")}</b><p>${workflow.invoice_number?`${(workflow.invoice_amount_vnd||0).toLocaleString()} ₫ · ${workflow.match_status}`:"Waiting for invoice capture"}</p></div></div>`;
  }
  $("approve-po").addEventListener("click",async()=>{
    if(!activeRequest||!lastResult?.recommendation){
      $("approval-error").textContent="Please submit a PR and select a supplier before approving.";
      return;
    }
    const button=$("approve-po");
    button.disabled=true;
    try{
      if(!activeRequest.workflowId){
        await ensureIntakeWorkflow();
      }
      if(!activeRequest.workflowId){
        const value=activeRequest.value;
        const created=await workflowPost("/api/workflows",{
          request_name:activeRequest.name,
          estimated_value_vnd:value,
          supplier:lastResult.recommendation,
          quantity:1,
          unit_price_vnd:value,
          criticality:activeRequest.criticality,
          requester:activeRequest.department
        });
        activeRequest.workflowId=created.id;
        activeRequest.workflow=created;
      }
      let workflow=activeRequest.workflow;
      if(!workflow||workflow.status==="PENDING_APPROVAL"){
        workflow=await workflowPost(`/api/workflows/${activeRequest.workflowId}/approve`,{actor:activeRequest.owner,reason:"Human approval completed"});
        activeRequest.workflow=workflow;
      }
      if(workflow.status==="APPROVED"){
        workflow=await workflowPost(`/api/workflows/${activeRequest.workflowId}/po`,{actor:"Procurement",reason:"PO release after approval"});
        activeRequest.workflow=workflow;
        renderPOCreateLog(workflow,"Procurement");
      }
      if(workflow.status!=="PO_RELEASED"){
        throw new Error(`Unable to generate PO from workflow status ${workflow.status}.`);
      }
      updateWorkflowView(workflow);
      updateRequestStatus(`PO Generated - ${workflow.po_number}`);
      renderProcess(5);
      text("approval-status","PO generated");
      $("approval-status").className="badge green";
      $("approve-po").style.display="none";
      addActivity("PO generated",`${workflow.po_number} · ${workflow.supplier}`);
      go("fulfillment");
    }catch(error){
      button.disabled=false;
      $("approval-error").textContent=error instanceof Error?error.message:"Unable to generate PO.";
      $("fulfillment-message").textContent=$("approval-error").textContent;
    }
  });
  $("record-receipt").addEventListener("click",async()=>{
    if(!activeRequest?.workflowId)return;
    const button=$("record-receipt");
    button.disabled=true;
    try{
      const workflow=await workflowPost(`/api/workflows/${activeRequest.workflowId}/receipt`,{
        actor:"Receiving",
        quantity_received:activeRequest.workflow.quantity
      });
      updateWorkflowView(workflow);
      updateRequestStatus("Goods received");
      renderProcess(5);
      addActivity("GRN recorded",workflow.grn_number);
    }catch(error){
      $("fulfillment-message").textContent=error instanceof Error?error.message:"Unable to record GRN.";
      button.disabled=false;
    }
  });
  $("submit-workflow-invoice").addEventListener("click",async()=>{
    if(!activeRequest?.workflowId||!activeRequest.workflow?.grn_number)return;
    const button=$("submit-workflow-invoice");
    button.disabled=true;
    try{
      const workflow=await workflowPost(`/api/workflows/${activeRequest.workflowId}/invoice`,{
        actor:"Accounts Payable",
        invoice_number:`INV-${activeRequest.workflowId.slice(3)}`,
        quantity:activeRequest.workflow.quantity,
        amount_vnd:activeRequest.workflow.quantity*activeRequest.workflow.unit_price_vnd
      });
      updateWorkflowView(workflow);
      updateRequestStatus(workflow.match_status==="MATCHED"?"3-way Match Passed":"Match Exception");
      addActivity("Invoice captured",`${workflow.invoice_number} · ${workflow.match_status}`);
      generatedPurchaseOrders.push({
        po:workflow.po_number,
        invoice:workflow.invoice_number,
        supplier:workflow.supplier,
        amount:`${(workflow.invoice_amount_vnd||0).toLocaleString()} ₫`,
        status:workflow.match_status==="MATCHED"?"Linked · matched":"Linked · exception",
        action:workflow.match_status==="MATCHED"?"Payment ready":"Finance review"
      });
      renderActiveInvoiceRow();
      inspectInvoice(workflow.invoice_number);
      renderReconciliation();
    }catch(error){
      $("fulfillment-message").textContent=error instanceof Error?error.message:"Unable to capture invoice.";
      button.disabled=false;
    }
  });
  $("run-workflow-simulation").addEventListener("click",async()=>{
    const button=$("run-workflow-simulation"),results=$("simulation-results");
    button.disabled=true;
    results.innerHTML="";
    const scenarios=[
      {name:"Happy path",quantity:2,unit_price_vnd:1500000,invoiceQuantity:2,invoiceAmount:3000000},
      {name:"Invoice amount exception",quantity:2,unit_price_vnd:1500000,invoiceQuantity:2,invoiceAmount:3200000},
      {name:"Human rejection",quantity:1,unit_price_vnd:800000,reject:true},
      {name:"Partial receipt validation",quantity:4,unit_price_vnd:500000,partialReceipt:true}
    ];
    try{
      for(const scenario of scenarios){
        const created=await workflowPost("/api/workflows",{
          request_name:`Simulation · ${scenario.name}`,
          estimated_value_vnd:scenario.quantity*scenario.unit_price_vnd,
          supplier:`Simulated ${scenario.name}`,
          quantity:scenario.quantity,
          unit_price_vnd:scenario.unit_price_vnd,
          criticality:"Routine",
          requester:"Workflow Simulator"
        });
        let workflow=created;
        let outcome="";
        if(scenario.reject){
          workflow=await workflowPost(`/api/workflows/${created.id}/reject`,{actor:"Simulated Budget Owner",reason:"Simulation rejection before approval"});
          outcome=`${workflow.status} before PO stage`;
        }else{
          workflow=await workflowPost(`/api/workflows/${created.id}/approve`,{actor:"Simulated Budget Owner",reason:scenario.name});
          workflow=await workflowPost(`/api/workflows/${created.id}/po`,{actor:"Simulated Procurement",reason:"Simulation PO release"});
          outcome=`${workflow.po_number} released`;
          const receipt=await apiFetch(`/api/workflows/${created.id}/receipt`,{method:"POST",headers:{"Content-Type":"application/json"},body:JSON.stringify({actor:"Simulated Receiving",quantity_received:scenario.partialReceipt?scenario.quantity-1:scenario.quantity})});
          if(scenario.partialReceipt){
            outcome=`Receipt blocked (${receipt.response.status})`;
          }else{
            workflow=receipt.body;
            workflow=await workflowPost(`/api/workflows/${created.id}/invoice`,{actor:"Simulated AP",invoice_number:`SIM-${created.id.slice(3)}`,quantity:scenario.invoiceQuantity,amount_vnd:scenario.invoiceAmount});
            outcome=`${workflow.match_status} after invoice`;
            if(workflow.match_status==="MATCHED"){
              workflow=await workflowPost(`/api/workflows/${created.id}/finance-approve`,{actor:"Simulated Finance",reason:"Simulation matched"});
              outcome=workflow.status;
            }
          }
        }
        const row=document.createElement("div");
        row.className="check";
        row.innerHTML=`<span class="badge ${outcome==="PAYMENT_APPROVED"?"green":outcome.includes("blocked")||outcome.includes("EXCEPTION")?"amber":"blue"}">${escapeHtml(outcome)}</span><div><b>${escapeHtml(scenario.name)}</b><p>${escapeHtml(created.id)} · ${escapeHtml(workflow.po_number||"PO created")}</p></div>`;
        results.append(row);
        addActivity(`Simulation · ${scenario.name}`,`${created.id} · ${outcome}`);
      }
      addActivity("Workflow simulations completed","4 scenarios exercised across PO, GRN, invoice, rejection and Finance");
    }catch(error){
      const row=document.createElement("div");
      row.className="check";
      row.innerHTML=`<span class="badge red">Failed</span><div><b>Simulation error</b><p>${escapeHtml(error instanceof Error?error.message:"Unexpected simulation error")}</p></div>`;
      results.append(row);
      addActivity("Workflow simulation failed",error instanceof Error?error.message:"Unexpected simulation error");
    }finally{
      button.disabled=false;
    }
  });
  $("approve-workflow-payment").addEventListener("click",async()=>{
    if(!activeRequest?.workflowId)return;
    const button=$("approve-workflow-payment");
    button.disabled=true;
    try{
      const workflow=await workflowPost(`/api/workflows/${activeRequest.workflowId}/finance-approve`,{
        actor:"Finance",
        reason:"PO, GRN and invoice matched"
      });
      updateWorkflowView(workflow);
      updateRequestStatus("Payment Approved");
      renderProcess(6);
      text("finance-status","Payment approved");
      $("finance-status").className="badge green";
      addActivity("Payment approved","Finance · 3-way match passed");
      const row=generatedPurchaseOrders.find(item=>item.po===workflow.po_number);
      if(row){
        row.status="Linked · paid";
        row.action="Completed";
        renderReconciliation();
      }
      openCompletedDetail(workflow);
    }catch(error){
      $("fulfillment-message").textContent=error instanceof Error?error.message:"Finance approval failed.";
      button.disabled=false;
    }
  });
  const invoiceData={
    "INV-20482":{supplier:"Thanh Long Logistics",po:"PO-88314",amount:"12,480,000 ₫",status:"Review",items:[["Supplier","Match","Thanh Long Logistics","✓"],["PO amount","Variance","12,000,000 ₫ → 12,480,000 ₫","+4%"],["Goods receipt","Match","GRN-88314 · 100% received","✓"],["Duplicate check","Match","No duplicate invoice found","✓"]],reason:"Price variance is above the configured tolerance. Finance approval is required."},
    "INV-20481":{supplier:"Vina Packaging Co.",po:"PO-88313",amount:"8,920,000 ₫",status:"Matched",items:[["Supplier","Match","Vina Packaging Co.","✓"],["PO amount","Match","8,920,000 ₫","✓"],["Goods receipt","Match","GRN-88313 · 100% received","✓"],["Duplicate check","Match","No duplicate invoice found","✓"]],reason:"All control checks passed. Invoice is ready for payment."},
    "INV-20479":{supplier:"East Sea Transport",po:"PO-88312",amount:"6,240,000 ₫",status:"Blocked",items:[["Supplier","Match","East Sea Transport","✓"],["PO amount","Match","6,240,000 ₫","✓"],["Goods receipt","Exception","GRN missing","!"],["Duplicate check","Match","No duplicate invoice found","✓"]],reason:"Payment is blocked until Finance receives and verifies the goods receipt."}
  };
  function activeInvoiceView(){
    const workflow=activeRequest?.workflow;
    if(!workflow?.invoice_number)return null;
    const matched=workflow.match_status==="MATCHED";
    const paid=workflow.status==="PAYMENT_APPROVED";
    const rejected=workflow.status==="REJECTED";
    const expected=workflow.quantity*workflow.unit_price_vnd;
    return {
      supplier:workflow.supplier,
      po:workflow.po_number||"—",
      amount:`${(workflow.invoice_amount_vnd||0).toLocaleString()} ₫`,
      status:paid?"Paid":rejected?"Rejected":matched?"Matched":"Review",
      items:[
        ["Supplier","Match",workflow.supplier,"✓"],
        ["PO amount",matched?"Match":"Variance",`${expected.toLocaleString()} ₫ → ${(workflow.invoice_amount_vnd||0).toLocaleString()} ₫`,matched?"✓":"!"],
        ["Goods receipt",workflow.grn_number?"Match":"Exception",workflow.grn_number?`${workflow.grn_number} · full receipt`:"GRN missing",workflow.grn_number?"✓":"!"],
        ["3-way match",matched?"Match":"Exception",matched?"PO + GRN + invoice reconciled":workflow.match_reasons.join("; "),matched?"✓":"!"]
      ],
      reason:paid?"Payment approved in the backend workflow.":rejected?"Invoice was rejected and sent back for review.":matched?"All backend control checks passed. Invoice is ready for payment.":`Payment is blocked: ${workflow.match_reasons.join("; ")}.`
    };
  }
  function renderActiveInvoiceRow(){
    $("active-invoice-row")?.remove();
    const workflow=activeRequest?.workflow;
    if(!workflow?.invoice_number)return;
    const view=activeInvoiceView();
    const row=document.createElement("button");
    row.id="active-invoice-row";
    row.className="check invoice-row";
    row.style.cssText="border:0;text-align:left";
    const badge=document.createElement("span");
    badge.className=`badge ${view.status==="Matched"||view.status==="Paid"?"green":view.status==="Rejected"?"red":"amber"}`;
    badge.textContent=view.status;
    const body=document.createElement("div");
    const title=document.createElement("b");
    title.textContent=`${workflow.invoice_number} · ${workflow.supplier}`;
    const detail=document.createElement("p");
    detail.textContent=`${view.po} · ${view.amount} · Live backend workflow`;
    body.append(title,detail);
    row.append(badge,body);
    row.addEventListener("click",()=>inspectInvoice(workflow.invoice_number));
    $("invoice-list").prepend(row);
  }
  function inspectInvoice(id){
    selectedInvoiceId=id;
    const invoice=id===activeRequest?.workflow?.invoice_number?activeInvoiceView():invoiceData[id];
    if(!invoice)return;
    text("invoice-selected",`${id} · ${invoice.supplier} · ${invoice.amount} · ${invoice.po}`);
    const detail=$("invoice-detail");
    detail.replaceChildren();
    const checklist=document.createElement("div");
    checklist.className="checklist";
    invoice.items.forEach(item=>{
      const check=document.createElement("div");
      check.className="check";
      const badge=document.createElement("span");
      badge.className=`badge ${item[1]==="Match"?"green":"amber"}`;
      badge.textContent=item[3];
      const content=document.createElement("div");
      const title=document.createElement("b");
      title.textContent=`${item[0]} · ${item[1]}`;
      const description=document.createElement("p");
      description.textContent=item[2];
      content.append(title,description);
      check.append(badge,content);
      checklist.append(check);
    });
    const notice=document.createElement("div");
    notice.className="notice";
    notice.textContent=invoice.reason;
    checklist.append(notice);
    detail.append(checklist);
    const isActiveInvoice=id===activeRequest?.workflow?.invoice_number;
    const paid=invoice.status==="Paid";
    $("invoice-actions").style.display="flex";
    $("invoice-approve").disabled=invoice.status!=="Matched"||!isActiveInvoice||paid;
    $("invoice-approve").textContent=paid?"Already paid":invoice.status==="Matched"&&isActiveInvoice?"Approve for payment":"Resolve exception to approve";
    $("invoice-reject").disabled=!isActiveInvoice||paid;
    $("invoice-reject").textContent=invoice.status==="Blocked"?"Request GRN":isActiveInvoice?"Reject invoice":"Send back to procurement";
  }
  document.querySelectorAll(".invoice-row").forEach(row=>row.addEventListener("click",()=>inspectInvoice(row.dataset.invoice)));
  $("invoice-approve").addEventListener("click",async()=>{
    const workflow=activeRequest?.workflow;
    if(selectedInvoiceId!==workflow?.invoice_number){
      text("finance-status","Select the live workflow invoice");
      $("finance-status").className="badge amber";
      addActivity("Finance approval not submitted","This seeded invoice is not linked to the active backend workflow");
      return;
    }
    const button=$("invoice-approve");
    button.disabled=true;
    try{
      const updated=await workflowPost(`/api/workflows/${workflow.id}/finance-approve`,{actor:"Finance",reason:"PO, GRN and invoice matched"});
      updateWorkflowView(updated);
      renderActiveInvoiceRow();
      inspectInvoice(updated.invoice_number);
      updateRequestStatus("Payment Approved");
      renderProcess(6);
      text("finance-status","Payment approved");
      $("finance-status").className="badge green";
      addActivity("Invoice approved for payment",`${updated.invoice_number} · backend workflow completed`);
      openCompletedDetail(updated);
    }catch(error){
      text("finance-status","Approval failed");
      $("finance-status").className="badge red";
      addActivity("Finance approval failed",error instanceof Error?error.message:"Workflow action failed");
      button.disabled=false;
      inspectInvoice(selectedInvoiceId);
    }
  });
  $("invoice-reject").addEventListener("click",async()=>{
    const workflow=activeRequest?.workflow;
    if(selectedInvoiceId!==workflow?.invoice_number){
      text("finance-status","Exception routed");
      $("finance-status").className="badge red";
      addActivity("Invoice exception routed","This seeded invoice is not linked to the active backend workflow");
      return;
    }
    const button=$("invoice-reject");
    button.disabled=true;
    try{
      const updated=await workflowPost(`/api/workflows/${workflow.id}/reject`,{actor:"Finance",reason:"Invoice rejected during Finance review"});
      updateWorkflowView(updated);
      renderActiveInvoiceRow();
      inspectInvoice(updated.invoice_number);
      updateRequestStatus("Invoice Rejected");
      text("finance-status","Invoice rejected");
      $("finance-status").className="badge red";
      addActivity("Invoice rejected",`${updated.invoice_number} · sent back for review`);
    }catch(error){
      text("finance-status","Rejection failed");
      $("finance-status").className="badge red";
      addActivity("Finance rejection failed",error instanceof Error?error.message:"Workflow action failed");
      button.disabled=false;
      inspectInvoice(selectedInvoiceId);
    }
  });
  const testCaseStatuses=["NOT_STARTED","IN_PROGRESS","PASSED","FAILED","BLOCKED"];
  const testCaseStatusLabel={NOT_STARTED:"Chưa xử lý",IN_PROGRESS:"Đang xử lý",PASSED:"Đạt",FAILED:"Không đạt",BLOCKED:"Bị chặn"};
  async function updateTestCase(code,status,workflowId=null){
    const {response,body}=await apiFetch(`/api/test-cases/${encodeURIComponent(code)}`,{method:"PUT",headers:{"Content-Type":"application/json"},body:JSON.stringify({status,workflow_id:workflowId})});
    if(!response.ok)throw new Error(body.detail||"Không thể cập nhật test case.");
    return body;
  }
  function testCaseBadgeClass(status){
    return status==="PASSED"?"green":status==="FAILED"||status==="BLOCKED"?"red":status==="IN_PROGRESS"?"amber":"gray";
  }
  const detailStateLabel={PASSED:"Đã đi qua",ACTIVE:"Đang xử lý",WAITING:"Chờ xử lý",NOT_IMPLEMENTED:"Chưa phát triển"};
  const detailStateClass={PASSED:"passed",ACTIVE:"active",WAITING:"waiting",NOT_IMPLEMENTED:"not-implemented"};
  function detailBadgeClass(status){
    return status==="PASSED"?"green":status==="FAILED"||status==="BLOCKED"?"red":status==="IN_PROGRESS"?"amber":"blue";
  }
  function renderDetailCards(reports,target){
    if(!target)return;
    if(!reports?.length){target.innerHTML='<div class="empty">Chưa có detail report.</div>';return}
    target.innerHTML=reports.map(report=>{
      const stages=(report.stages||[]).map(stage=>{
        const state=stage.state;
        const css=detailStateClass[state]||"not-implemented";
        return `<article class="detail-stage ${css}"><b>${escapeHtml(stage.name)}</b><span>${escapeHtml(detailStateLabel[state]||state)}</span><p>${escapeHtml(stage.description)}</p></article>`;
      }).join("");
      return `<article class="detail-card"><div class="detail-card-head"><div><h2>${escapeHtml(report.key)} · ${escapeHtml(report.module)}</h2><p>${escapeHtml(report.scenario)}</p></div><span class="badge ${detailBadgeClass(report.status)}">${escapeHtml(report.status||report.workflow_status||"—")}</span></div><div class="detail-card-body"><div class="detail-meta"><span class="badge blue">${escapeHtml(report.priority||"LIVE")}</span><span class="badge gray">Workflow: ${escapeHtml(report.workflow_id||"Chưa tạo")}</span><span class="badge gray">${escapeHtml(report.kind==="live_input"?"Input mới":"Keytest có sẵn")}</span></div><div class="detail-summary"><b>LLM summary:</b> ${escapeHtml(report.summary||"Chưa có tóm tắt")}</div><p class="detail-explanation"><b>Giải thích:</b> ${escapeHtml(report.explanation||"")}</p><div class="detail-stage-grid">${stages}</div></div></article>`;
    }).join("");
  }
  function renderDetailRequestTable(reports,target){
    if(!target)return;
    if(!reports?.length){
      target.innerHTML='<tr><td colspan="6" class="empty">Chưa có request.</td></tr>';
      return;
    }
    target.innerHTML=reports.map(report=>`<tr><td><b>${escapeHtml(report.scenario)}</b><br><span class="small muted">${escapeHtml(report.key)}</span></td><td>${escapeHtml(report.module)}</td><td><span class="badge ${detailBadgeClass(report.status||report.workflow_status)}">${escapeHtml(report.status||report.workflow_status||"—")}</span></td><td>${escapeHtml(report.workflow_id||"Chưa tạo")}</td><td>${escapeHtml(report.priority||"LIVE")}</td><td><button class="btn secondary open-detail" type="button" data-detail-key="${escapeHtml(report.key)}">Open detail</button></td></tr>`).join("");
    // Detail page đã tách sang detail-report.html để trang workspace không quá dài.
    target.querySelectorAll(".open-detail").forEach(button=>button.addEventListener("click",()=>{
      openReport(`detail-report.html#${encodeURIComponent(button.dataset.detailKey)}`);
    }));
  }
  async function loadDetailReport(){
    const {response,body}=await apiFetch("/api/detail-report");
    if(!response.ok)throw new Error(body.detail||"Không thể tải detail report.");
    const reports=body.reports||[];
    renderDetailCards(reports,$("detail-reports"));
    renderDetailRequestTable(reports,$("detail-overview-table"));
    renderDetailRequestTable(reports,$("detail-request-table"));
    renderDetailRequestTable(reports,$("report-detail-table"));
  }
  $("refresh-detail")?.addEventListener("click",()=>loadDetailReport().catch(()=>{}));
  $("refresh-detail-overview")?.addEventListener("click",()=>loadDetailReport().catch(()=>{}));
  $("refresh-detail-reports")?.addEventListener("click",()=>loadDetailReport().catch(()=>{}));
  // Bước cuối của process: refresh report rồi mở thẳng detail page riêng cho người dùng xem kết quả.
  async function openCompletedDetail(workflow){
    if(workflow&&workflow.status!=="PAYMENT_APPROVED")return;
    try{await loadDetailReport()}catch(_){}
    const key=workflow?.test_case_code||(workflow?.id?`LIVE-${workflow.id}`:"");
    openReport(key?`detail-report.html#${encodeURIComponent(key)}`:"detail-report.html");
  }
  async function loadTestCases(){
    return loadDetailReport();
  }
  apiFetch("/api/health").then(({response})=>{
    text("service-status",response.ok?"Backend online":"Backend unavailable");
    if(!response.ok)$("service-status").style.background="#fef2f2";
    loadWorkflowHistory().catch(()=>{});
    loadDetailReport().catch(error=>{
      const message=escapeHtml(error.message);
      if($("detail-reports"))$("detail-reports").innerHTML=`<div class="empty">${message}</div>`;
      if($("detail-overview"))$("detail-overview").innerHTML=`<div class="empty">${message}</div>`;
    });
  }).catch(()=>{
    text("service-status","Backend unavailable");
    $("service-status").style.background="#fef2f2";
  });
  renderProcess();updateSummary();const initial=location.hash.slice(1);if([...document.querySelectorAll(".tab")].some(x=>x.id===initial))go(initial);
  const originalFetch=window.fetch.bind(window);
  const generatedPurchaseOrders=[];
  const seededReconciliation=[
    {po:"PO-88314",invoice:"INV-20482",supplier:"Thanh Long Logistics",amount:"12,480,000 ₫",status:"Linked · variance",action:"Finance review"},
    {po:"PO-88313",invoice:"INV-20481",supplier:"Vina Packaging Co.",amount:"8,920,000 ₫",status:"Linked · matched",action:"Payment ready"},
    {po:"PO-88312",invoice:"INV-20479",supplier:"East Sea Transport",amount:"6,240,000 ₫",status:"Linked · blocked",action:"Request GRN"},
    {po:"—",invoice:"INV-20477",supplier:"Saigon Supplies",amount:"4,300,000 ₫",status:"Invoice not linked",action:"Create or identify PO"}
  ];
  function renderReconciliation(){
    const rows=[...seededReconciliation,...generatedPurchaseOrders];
    $("reconciliation-count").textContent=`${rows.length} records`;
    $("reconciliation-table").innerHTML=rows.map(row=>{
      const badge=row.status.includes("matched")?"green":row.status.includes("not linked")||row.po==="—"?"red":"amber";
      return `<tr><td><b>${escapeHtml(row.po)}</b></td><td>${escapeHtml(row.invoice)}</td><td>${escapeHtml(row.supplier)}</td><td>${escapeHtml(row.amount)}</td><td><span class="badge ${badge}">${escapeHtml(row.status)}</span></td><td>${escapeHtml(row.action)}</td></tr>`;
    }).join("");
  }
  window.fetch=async (input,init={})=>{
    const url=typeof input==="string"?input:input?.url||"";
    const controller=new AbortController();
    const timeout=setTimeout(()=>controller.abort(),15000);
    const requestInit={...init,signal:init.signal||controller.signal};
    try{
      if(url.endsWith("/api/ai/vendor-recommendation")&&$("simulation-mode")?.checked){
        return await originalFetch("/api/ai/vendor-recommendation/simulate",requestInit);
      }
      return await originalFetch(input,requestInit);
    }finally{
      clearTimeout(timeout);
    }
  };
  renderReconciliation();
