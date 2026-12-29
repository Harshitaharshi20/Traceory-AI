'use strict';
fetch('/openapi.json').then(r=>r.json()).then(schema=>{
 const root=document.getElementById('endpoints');
 Object.entries(schema.paths).forEach(([path,ops])=>Object.entries(ops).forEach(([method,op])=>{
 const card=document.createElement('article');card.className='panel docs-panel';const title=document.createElement('h2');title.textContent=method.toUpperCase()+' '+path;card.append(title);
 const desc=document.createElement('p');desc.textContent=op.summary||'';card.append(desc);
 for(const param of op.parameters||[]){const p=document.createElement('p');p.textContent=param.in+' '+param.name+(param.required?' (required)':' (optional)');card.append(p);}
 if(op.requestBody){const p=document.createElement('p');p.textContent='Request: '+Object.keys(op.requestBody.content||{}).join(', ');card.append(p);}
 root.append(card);}));
}).catch(e=>{document.getElementById('endpoints').textContent='API schema unavailable.';});
