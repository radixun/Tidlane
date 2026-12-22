async page => {
 const standard = await (async page => {
 const checks=[], errors=[];
 await page.setViewportSize({width:1440,height:1000});
 await page.emulateMedia({reducedMotion:'no-preference'});
 await page.addInitScript(()=>{window.initialCardMotions=[];const animate=Element.prototype.animate;Element.prototype.animate=function(...args){if(this.matches('.chat-card'))window.initialCardMotions.push(this.dataset.thread);return animate.apply(this,args);};});
 await page.goto('http://127.0.0.1:43186/');
 page.on('pageerror',e=>errors.push(e.message));
 const check=(value,label)=>{if(!value)throw Error(label);checks.push(label)};
 const control=async value=>{const response=await page.request.post('http://127.0.0.1:43186/control',{data:value});check(response.ok(),'Test control accepted');};
 let f=page.frames().find(frame=>frame.url().includes('/app'));
 const card=id=>f.locator(`[data-thread="${id}"]`);
 const column=id=>f.locator(`[data-column="${id}"]`);
 const install=async()=>f.evaluate(()=>{
  window.motion={calls:[],frames:[],contentCalls:[]};
  const original=Element.prototype.animate;
  Element.prototype.animate=function(keys,options){
   const animation=original.call(this,keys,options);
   if(this.matches('[data-card-part],.card-change-layer')) window.motion.contentCalls.push({id:this.closest('.chat-card')?.dataset.thread,duration:options.duration});
   if(this.matches('.chat-card')){
    const entry={id:this.dataset.thread,start:performance.now(),duration:options.duration,keys,frames:[]};
    window.motion.calls.push(entry);
    const sample=()=>{const r=this.getBoundingClientRect();entry.frames.push({time:performance.now()-entry.start,x:r.x,y:r.y,transform:getComputedStyle(this).transform,connected:this.isConnected,playState:animation.playState});if(animation.playState==='running')requestAnimationFrame(sample)};
    sample();
    animation.finished.then(()=>{entry.end='finished'},()=>{entry.end='cancelled'});
   }
   return animation;
  };
 });
 const reset=()=>f.evaluate(()=>{window.motion.calls=[];});
 const settled=()=>f.waitForFunction(()=>document.getAnimations().every(a=>!a.effect?.target?.matches('.chat-card')));
 const calls=()=>f.evaluate(()=>window.motion.calls);
 const waitMove=(id,col)=>f.waitForFunction(([id,col])=>document.querySelector(`[data-thread="${id}"]`)?.closest('[data-column]')?.dataset.column===col,[id,col]);
 await card('fixture-c').waitFor();await settled();check(await f.evaluate(()=>window.initialCardMotions.length===0),'First board load has no movement');await install();
 await page.waitForTimeout(1200);check((await calls()).length===0,'Unchanged one-second status poll has no movement');
 await f.getByRole('textbox',{name:'Message',exact:true}).fill('Keep this draft during automatic movement.');
 await control({id:'fixture-a',status:'in_progress'});await waitMove('fixture-a','in_progress');await settled();
 const automatic=await calls();
 check(automatic.some(c=>c.id==='fixture-a'&&c.duration===260),'Automatic cross-column move uses 260 ms');
 check(automatic.some(c=>c.id==='fixture-c'&&c.duration===190),'Source neighbors shift for 190 ms');
 const flight=automatic.find(c=>c.id==='fixture-a');
 check(flight.frames.filter(s=>s.playState==='running').length>=3,'Automatic move has multiple rendered frames');
 check(Math.abs(flight.frames[0].x-flight.frames.at(-1).x)>200,'Automatic move travels between columns');
 check(flight.end==='finished','Automatic move finishes');
 check(await f.getByRole('textbox',{name:'Message',exact:true}).inputValue()==='Keep this draft during automatic movement.','Composer draft survives the automatic move');
 check(await f.getByRole('textbox',{name:'Message',exact:true}).evaluate(el=>el===document.activeElement),'Composer keeps focus during movement');
 await reset();await control({id:'fixture-a',status:'completed'});await waitMove('fixture-a','completed');await settled();
 check((await calls()).some(c=>c.id==='fixture-a'&&c.duration===260),'Completion moves to Done with animation');
 // Use a real drag. The final pointer position is the start of placement.
 await reset();
 await card('fixture-c').dragTo(column('in_progress').locator('.column-content'),{sourcePosition:{x:35,y:18},targetPosition:{x:100,y:30}});
 await waitMove('fixture-c','in_progress');await settled();
 const manual=await calls(), placement=manual.find(c=>c.id==='fixture-c');
 check(!placement,'Manual drop has no placement animation');
 
 check(manual.some(c=>c.id==='fixture-d'&&c.duration===190),'Manual drop shifts source neighbors');
 // A second drag within one column also shifts adjacent cards.
 await reset();
 const currentOrder=await column('in_progress').locator('.chat-card').evaluateAll(cards=>cards.map(c=>c.dataset.thread));
 const reorderTarget=currentOrder[0]==='fixture-c'?currentOrder.at(-1):currentOrder[0];
 await card('fixture-c').dragTo(card(reorderTarget),{sourcePosition:{x:35,y:18},targetPosition:{x:110,y:15}});
 await f.waitForFunction(target=>{const ids=Array.from(document.querySelectorAll('[data-column="in_progress"] .chat-card')).map(c=>c.dataset.thread);return ids.indexOf('fixture-c')===ids.indexOf(target)-1;},reorderTarget);
 await settled();
 check((await calls()).some(c=>c.id!=='fixture-c'&&c.duration===190),'Same-column reorder shifts adjacent cards');
 // A rejected move must leave data and motion in the old column.
 await reset();await control({fail_next:true});
 await card('fixture-d').dragTo(column('completed').locator('.column-content'),{sourcePosition:{x:35,y:18},targetPosition:{x:100,y:30}});
 await f.getByRole('alert').waitFor();
 await waitMove('fixture-d','not_started');
 check(await card('fixture-d').evaluate(el=>el.closest('[data-column]').dataset.column)==='not_started','Rejected move retains the source column');
 check(!(await calls()).some(c=>c.id==='fixture-d'&&c.duration===160),'Rejected manual move has no placement animation');
 await f.getByRole('button',{name:'Dismiss Error',exact:true}).click().catch(()=>{});
 // System preference disables JS animations, not only CSS transitions.
 await page.emulateMedia({reducedMotion:'reduce'});await reset();
 await control({id:'fixture-d',status:'in_progress'});await waitMove('fixture-d','in_progress');await settled();
 check((await calls()).length===0,'Reduced motion disables all card movement');
 await page.emulateMedia({reducedMotion:'no-preference'});
 await settled();await reset();
 await control({id:'fixture-d',status:'completed'});await waitMove('fixture-d','completed');await settled();
 check((await calls()).some(c=>c.id==='fixture-d'&&c.duration===260),'Completion keeps cross-column movement');
 await page.getByRole('button',{name:'Light / Dark',exact:true}).click();
 await f.waitForFunction(()=>document.documentElement.dataset.theme==='dark');
 await page.screenshot({animations:'disabled',path:'.agent-work/transitions/cards-dark.png'});
 await page.getByRole('button',{name:'Light / Dark',exact:true}).click();
 await f.waitForFunction(()=>document.documentElement.dataset.theme==='light');
 await settled();
 await page.screenshot({animations:'disabled',path:'.agent-work/transitions/cards-light.png'});
 check(await card('fixture-b').locator('.card-result').textContent().then(s=>s.endsWith('The full result is ready for review.')),'Long summary retains its last sentence');
 check(await f.locator('.chat-card').evaluateAll(elements=>elements.every(el=>!el.style.zIndex&&getComputedStyle(el).transform==='none')),'Finished animations release transforms and layers');
 check(errors.length===0,'No browser errors');
 return {checks, automatic, manual, errors};
})(page);
 const overlap = await (async page => {
 const checks=[],errors=[];page.on('pageerror',e=>errors.push(e.message));
 const check=(v,s)=>{if(!v)throw Error(s);checks.push(s)};
 const control=value=>page.request.post('http://127.0.0.1:43186/control',{data:value});
 await page.goto('http://127.0.0.1:43186/?fast=1');
 const f=page.frames().find(frame=>frame.url().includes('/app'));
 await f.locator('[data-thread="fixture-f"]').waitFor();
 await f.evaluate(()=>{
  window.motion={calls:[],contentCalls:[]};const original=Element.prototype.animate;
  Element.prototype.animate=function(keys,options){const animation=original.call(this,keys,options);if(this.matches('[data-card-part],.card-change-layer'))window.motion.contentCalls.push({id:this.closest('.chat-card')?.dataset.thread,duration:options.duration});if(this.matches('.chat-card')){const entry={id:this.dataset.thread,start:performance.now(),duration:options.duration,keys,frames:[]};window.motion.calls.push(entry);const sample=()=>{const r=this.getBoundingClientRect();entry.frames.push({time:performance.now()-entry.start,x:r.x,y:r.y,connected:this.isConnected,state:animation.playState});if(animation.playState==='running')requestAnimationFrame(sample)};sample();animation.finished.then(()=>entry.end='finished',()=>entry.end='cancelled');}return animation;};
 });
 const waitMove=(id,col)=>f.waitForFunction(([id,col])=>document.querySelector(`[data-thread="${id}"]`)?.closest('[data-column]')?.dataset.column===col,[id,col]);
 const settled=()=>f.waitForFunction(()=>document.getAnimations().every(a=>!a.effect?.target?.matches('.chat-card')));
 const calls=()=>f.evaluate(()=>window.motion.calls);
 await settled();await f.evaluate(()=>window.motion.calls=[]);
 await control({id:'fixture-f',status:'in_progress'});await waitMove('fixture-f','in_progress');
 check(await f.evaluate(()=>document.getAnimations().some(a=>a.effect?.target?.dataset.thread==='fixture-f')),'First flight is active before the next update');
 await control({id:'fixture-f',status:'completed'});await waitMove('fixture-f','completed');await settled();
 const rapid=(await calls()).filter(c=>c.id==='fixture-f');
 check(rapid.length===2&&rapid[0].end==='cancelled'&&rapid[1].end==='finished','Rapid update replaces one flight and finishes at the latest destination');
 const last=rapid[0].frames.filter(s=>s.connected&&s.state==='running').at(-1),first=rapid[1].frames[0];
 check(Math.hypot(last.x-first.x,last.y-first.y)<100,'Replacement starts from the visible position');
 await page.waitForTimeout(400);
 check((await calls()).filter(c=>c.id==='fixture-f').length===2,'Unchanged rapid polls do not restart animation');
 // Focus follows a card across parents. Later input keeps focus.
 await f.locator('[data-thread="fixture-g"]').press('Enter');
 await control({id:'fixture-g',status:'in_progress'});await waitMove('fixture-g','in_progress');
 check(await f.locator('[data-thread="fixture-g"]').evaluate(el=>el===document.activeElement),'Keyboard focus follows the moved card');
 await f.getByRole('textbox',{name:'Message',exact:true}).fill('Keep the latest input focus.');await settled();
 check(await f.getByRole('textbox',{name:'Message',exact:true}).evaluate(el=>el===document.activeElement),'Animation completion does not take focus from the input');
 // Cancel in flight when the user scrolls.
 await page.setViewportSize({width:1440,height:800});
 await f.waitForFunction(()=>{const board=document.querySelector('.board');return board.scrollHeight>board.clientHeight;});
 await f.evaluate(()=>{document.querySelector('.board').scrollTop=0;window.motion.calls=[];});
 await f.locator('.board').hover({position:{x:8,y:100}});
 await control({id:'fixture-g',status:'completed'});await waitMove('fixture-g','completed');
 check(await f.evaluate(()=>document.getAnimations().some(a=>a.effect?.target?.dataset.thread==='fixture-g')),'The card is moving before the scroll.');
 await page.mouse.wheel(0,80);
 await f.waitForTimeout(80);await settled();
 check(await f.locator('.board').evaluate(el=>el.scrollTop>0),'Desktop board scrolls during the test');
 check((await calls()).filter(c=>c.id==='fixture-g').some(c=>c.end==='cancelled'),'Scrolling cancels the current flight');
 await f.evaluate(()=>{document.querySelector('.board').scrollTop=0;});
 await page.setViewportSize({width:900,height:850});await settled();await f.evaluate(()=>window.motion.calls=[]);
 await control({id:'fixture-g',move:'closed'});await waitMove('fixture-g','closed');await settled();
 check(!(await calls()).some(c=>c.id==='fixture-g'),'An offscreen destination has no flight');
 check(await f.locator('.board').evaluate(el=>el.scrollLeft===0),'Offscreen movement does not change horizontal scroll');
 await page.setViewportSize({width:1440,height:1000});
 // Starting an idea changes its ID. Placement must use the old idea ID.
 await f.getByRole('button',{name:'Clear Chat Selection',exact:true}).click();
 await f.getByRole('textbox',{name:'Message',exact:true}).fill('Check one-time idea conversion.');
 await f.getByRole('button',{name:'Create Card',exact:true}).click();
 const idea=f.locator('.idea-card').last();await idea.waitFor();const ideaId=await idea.getAttribute('data-thread');
 await f.evaluate(()=>window.motion.calls=[]);
 await control({delay_next_move:3});
 await idea.dragTo(f.locator('[data-column="in_progress"] .chat-card').first(),{sourcePosition:{x:35,y:18},targetPosition:{x:110,y:15}});
 await f.waitForFunction(id=>document.querySelector(`[data-thread="${id}"]`)?.closest('[data-column]')?.dataset.column==='in_progress',ideaId,{timeout:1000});
 check(await idea.count()===1,'Draft stays in the destination during delayed admission');
 await f.locator('[data-thread="fixture-idea-chat"]').waitFor();await settled();
 check(!(await f.locator(`[data-thread="${ideaId}"]`).count()),'Confirmed admission replaces the idea card');
 check(await f.evaluate(()=>window.motion.contentCalls.some(c=>c.id==='fixture-idea-chat'&&c.duration===320)),'Idea conversion uses a soft content transition');
 check(!(await calls()).some(c=>c.id==='fixture-idea-chat'&&c.keys.some(k=>k.transform)),'Idea conversion has no movement animation');
 // Freeze an observed intermediate frame for visual inspection only.
 await f.evaluate(()=>{window.motion.calls=[];window.pauseMotion=true;const animate=Element.prototype.animate;Element.prototype.animate=function(keys,options){const a=animate.call(this,keys,options);if(window.pauseMotion&&this.matches('.chat-card')){a.pause();a.currentTime=options.duration*0.35;}return a;};});
 await control({id:'fixture-h',status:'in_progress'});await waitMove('fixture-h','in_progress');
 await page.screenshot({path:'.agent-work/transitions/paused-mid-flight.png'});
 check(await f.locator('.work-composer').evaluate(el=>{const r=el.getBoundingClientRect();return el.contains(document.elementFromPoint(r.left+r.width/2,r.top+r.height/2));}),'Moving cards stay below the work input');
 await f.evaluate(()=>{window.pauseMotion=false;for(const a of document.getAnimations())if(a.effect?.target?.matches('.chat-card'))a.finish();});await settled();
 await f.waitForFunction(()=>Array.from(document.querySelectorAll('.chat-card')).every(c=>!c.style.zIndex&&getComputedStyle(c).transform==='none'));
 check(await f.locator('.chat-card').evaluateAll(cards=>cards.every(c=>!c.style.zIndex&&getComputedStyle(c).transform==='none')),'Animation cleanup releases every card');
 check(errors.length===0,'No browser errors');
 return {checks,rapid,errors};
})(page);
 return { standard, overlap };
}
