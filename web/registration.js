/* Verification-first signup. No password, code or email is persisted by this UI. */
(() => {
  'use strict';
  window.CrucibleRegistration = {create({api,context,panel,title,joined,signIn,startGitHub}) {
    const $=id=>document.getElementById(id), storageKey='crucible.registration.v1';
    if (!$('registration-panel')) return null;
    const methodChoice=$('registration-password-choice'),methodsBack=$('registration-methods-back');
    let flow=null,result=null,busy=false,epoch=0,timer=null,completion=null,startRequest=null,resendRequest=null,pollRequest=null;
    const controls=()=>[...$('registration-panel').querySelectorAll('button,input')];
    const bound=()=>({flow_id:flow.flow_id,binding:flow.binding});
    const message=(value='')=>{$('registration-error').textContent=value;$('registration-error').hidden=!value;};
    const save=()=>{try {if(flow)sessionStorage.setItem(storageKey,JSON.stringify(flow));else sessionStorage.removeItem(storageKey);} catch {}};
    const load=()=>{
      try {
        const text=sessionStorage.getItem(storageKey);if(!text||text.length>2048)return null;
        const value=JSON.parse(text);
        return /^[a-f0-9-]{36}$/.test(value.flow_id)&&/^[A-Za-z0-9_-]{43}$/.test(value.binding)&&
          typeof value.token==='string'&&value.token.length<=128&&['email','github'].includes(value.method)?value:null;
      }catch{return null;}
    };
    const makeFlow=(token,method='email')=>{
      const bytes=crypto.getRandomValues(new Uint8Array(32));
      const binding=btoa(String.fromCharCode(...bytes)).replace(/\+/g,'-').replace(/\//g,'_').replace(/=+$/,'');
      return {flow_id:crypto.randomUUID(),binding,token,method};
    };
    const snapshot=()=>({epoch,csrf:context().csrf,owner:context().accountId});
    const current=stamp=>stamp.epoch===epoch&&stamp.csrf===context().csrf&&stamp.owner===context().accountId;
    const active=()=>!$('registration-panel').hidden&&$('auth-dialog').open;
    const stop=()=>{clearTimeout(timer);timer=null;};
    function clearSecrets(){
      $('registration-code').value='';$('registration-password').value='';$('registration-password').type='password';
      const toggle=document.querySelector('[data-show-password="registration-password"]');
      toggle.textContent='Show';toggle.setAttribute('aria-label','Show password');
    }
    function render() {
      const step=result?.state==='github'?'email':result?.state||'email';
      const choose=step==='details'&&result.method==='email'&&context().github&&context().enabled&&!flow?.password_choice;
      for(const [id,visible] of [['registration-email-form',step==='email'],['registration-code-form',step==='verify'],
        ['registration-details-form',step==='details'&&(!choose||!methodChoice)],['registration-outcome',['existing_account','access_unavailable','complete','expired','cancelled'].includes(step)]])$(id).hidden=!visible;
      $('registration-github').hidden=!choose;
      $('registration-divider').hidden=$('registration-github').hidden;
      if(methodChoice)methodChoice.hidden=!choose;
      if(methodsBack)methodsBack.hidden=step!=='details'||result.method!=='email'||!flow?.password_choice||!context().github;
      $('registration-status').hidden=true;
      $('registration-secondary-actions').hidden=step==='access_unavailable';
      $('registration-resend').hidden=step!=='verify';
      $('registration-change-email').hidden=!['verify','details'].includes(step);
      $('registration-signin').hidden=step==='access_unavailable';
      $('registration-restart').hidden=!context().enabled||!['expired','cancelled'].includes(step);
      $('registration-password-field').hidden=result?.method==='github';
      $('registration-password').required=result?.method!=='github';
      if(step==='email')title('Join Crucible',result?.github_login?'GitHub connected as '+result.github_login+'. Verify your email to finish joining.':'Verify your email, then choose how to sign in.');
      if(step==='verify'){
        title('Check your email','Enter the eight-digit code for '+result.email+'.');
        const delivery=result.code_expires_at<=context().now?'expired':result.delivery;
        $('registration-status').textContent=delivery==='accepted'?'Check your inbox and spam folder.':
          delivery==='unconfirmed'?'We couldn’t confirm delivery. If a code arrives, it still works; otherwise try Resend.':
          delivery==='expired'?'This code has expired. Request another code to continue.':'Sending your code…';
        $('registration-status').hidden=false;
      }
      if(step==='details'){
        title(choose?'Choose how to sign in':'Finish joining','Email verified: '+result.email+'.');
        if(result.method==='github')$('registration-identity').textContent='Sign in with GitHub as '+result.github_login+'.';
        else $('registration-identity').textContent='';
      }
      if(step==='existing_account')title('You already have an account','Sign in with your password or linked GitHub account. To add or reset a password, use the email link from Sign in.');
      if(step==='access_unavailable')title('Contact us about your account','This email is already associated with an account whose access is inactive. Contact support@crucible.fail; signing up again will not restore access.');
      if(step==='complete')title('Your account was created','Sign in to continue. You do not need to join again.');
      if(step==='expired'||step==='cancelled')title(step==='expired'?'Signup expired':'Signup cancelled','No account was created. Start again when you’re ready.');
      for(const control of controls())control.disabled=busy;
      for(const id of ['registration-handle','registration-password','registration-change-email'])$(id).disabled=busy||Boolean(completion);
      const wait=Math.max(0,Math.ceil((result?.resend_at||0)-context().now));
      $('registration-resend').disabled=busy||wait>0;
      $('registration-resend').textContent=wait>0?'Resend code ('+wait+'s)':'Resend code';
      $('registration-join').textContent=busy&&step==='details'?'Joining…':completion?'Retry Join':'Join';
      $('registration-send').textContent=busy&&step==='email'?'Starting verification…':'Send verification code';
      $('registration-verify').textContent=busy&&step==='verify'?'Checking code…':'Continue';
      $('registration-panel').setAttribute('aria-busy',String(busy));
    }
    function focusDetails(){(methodChoice&&!methodChoice.hidden?$('registration-github'):$('registration-handle')).focus();}
    function tick() {
      stop();if(!active())return;
      if(result?.state==='verify'){
        if(result.expires_at<=context().now){result={...result,state:'expired'};render();return;}
        render();
        if(!busy&&['queued','sending','retry'].includes(result.delivery))void poll();
        timer=setTimeout(tick,2000);
      }
    }
    async function poll(){
      if(pollRequest||!flow)return;
      const stamp=snapshot();pollRequest=stamp;
      try {const data=await api('/api/auth/registration/status',bound());if(current(stamp)&&active()){result=data;render();}}
      catch(error){if(current(stamp)&&active())message('Couldn’t check delivery. You can still enter your code or try again.');}
      finally{if(pollRequest===stamp)pollRequest=null;}
    }
    // An in-flight delivery read must never roll back a later code/Join result.
    const begin=()=>{epoch++;stop();const stamp=snapshot();busy=true;message();render();return stamp;};
    async function open(token,{resume=true}={}) {
      const saved=resume?load():null;
      // The flag advertises new signup. A browser-bound flow must continue
      // when the session read lands on a compatibility-phase replica.
      if(context().accountId||(!context().enabled&&saved?.token!==token))return;
      stop();epoch++;busy=false;completion=null;startRequest=null;resendRequest=null;message();
      flow=saved?.token===token?saved:null;result=null;
      $('registration-code-form').reset();$('registration-details-form').reset();
      clearSecrets();
      panel();render();
      if(!flow){flow=makeFlow(token);$('registration-email').focus();return;}
      const stamp=snapshot();busy=true;render();
      try {
        const data=await api('/api/auth/registration/status',bound());
        if(!current(stamp)||!active())return;
        result=data;busy=false;render();
        if(data.state==='verify')$('registration-code').focus();
        if(data.suggested_handle)$('registration-handle').value=data.suggested_handle;
        if(data.state==='details')focusDetails();
        if(data.state==='email'){$('registration-email').value=data.email||'';$('registration-email').focus();}
      }catch(error){
        if(!current(stamp)||!active())return;
        if([401,403,404,409].includes(error.status)){
          flow=context().enabled?makeFlow(token):null;save();result=context().enabled?null:{state:'expired'};
        }
        message(context().enabled?'Your previous signup could not be resumed. Enter your email to start again.':
          'Your previous signup could not be resumed. Please try joining again shortly.');
      }finally{if(current(stamp)){busy=false;render();tick();}}
    }
    $('registration-email-form').addEventListener('submit',async event=>{
      event.preventDefault();if(busy||!flow||!$('registration-email-form').reportValidity())return;
      const email=$('registration-email').value.trim();
      const contact=flow.method==='github'&&Boolean(result?.github_login);
      if(!context().enabled&&!contact){message('New signup is temporarily unavailable. Please try again shortly.');return;}
      if(flow.method==='github'&&!contact){flow=makeFlow(flow.token);result=null;startRequest=null;}
      if(startRequest&&startRequest.email!==email){if(!contact)flow=makeFlow(flow.token);startRequest=null;}
      startRequest||=contact?{...bound(),email,request_id:crypto.randomUUID()}:{...bound(),admission_token:flow.token,email,method:'email'};
      save();const stamp=begin();
      try{
        const data=await api('/api/auth/registration/'+(contact?'email':'start'),startRequest);
        if(!current(stamp)||!active())return;
        result=data;busy=false;render();$('registration-code').focus();
      }catch(error){if(current(stamp)&&active())message(error.message);}
      finally{if(current(stamp)){busy=false;render();tick();}}
    });
    $('registration-code-form').addEventListener('submit',async event=>{
      event.preventDefault();if(busy||!flow)return;
      const code=$('registration-code').value.replace(/[\s-]/g,'');
      if(!/^\d{8}$/.test(code)){message('Enter the eight-digit code from your email.');$('registration-code').focus();return;}
      const stamp=begin();
      try{
        const data=await api('/api/auth/registration/verify',{...bound(),code});
        if(!current(stamp)||!active())return;
        result=data;busy=false;render();$('registration-code').value='';
        if(data.state==='details')focusDetails();else $('registration-signin').focus();
      }catch(error){if(current(stamp)&&active())message(error.message);}
      finally{if(current(stamp)){busy=false;render();tick();}}
    });
    $('registration-resend').addEventListener('click',async()=>{
      if(busy||!flow)return;
      resendRequest||={...bound(),request_id:crypto.randomUUID()};
      const stamp=begin();
      try{
        const data=await api('/api/auth/registration/resend',resendRequest);
        if(!current(stamp)||!active())return;
        resendRequest=null;result=data;
      }catch(error){if(current(stamp)&&active())message(error.message);}
      finally{if(current(stamp)){busy=false;render();tick();}}
    });
    $('registration-details-form').addEventListener('submit',async event=>{
      event.preventDefault();if(busy||!flow||!$('registration-details-form').reportValidity())return;
      completion||={...bound(),request_id:crypto.randomUUID(),handle:$('registration-handle').value.trim(),
        ...(result.method==='github'?{}:{password:$('registration-password').value})};
      const stamp=begin();
      try{
        const data=await api('/api/auth/registration/complete',completion);
        if(!current(stamp))return;
        reset();await joined(data);
      }catch(error){
        if(!current(stamp)||!active())return;
        if(error.status&&error.status<500)completion=null;
        message(completion?'The result wasn’t received. Retry Join to check the same request; it won’t create a duplicate account.':error.message);
      }finally{if(current(stamp)){busy=false;render();}}
    });
    async function restart(){
      if(busy||completion||!flow)return;
      const contactChange=result?.method==='github'&&['verify','details'].includes(result.state);
      if(!context().enabled&&!contactChange){message('Changing email is temporarily unavailable. Please try again shortly.');return;}
      const token=flow.token,stamp=begin();
      if(contactChange){
        try{
          const data=await api('/api/auth/registration/change-email',bound());
          if(current(stamp)){result=data;completion=startRequest=resendRequest=null;busy=false;render();$('registration-email').value=data.email||'';$('registration-email').focus();}
        }catch(error){if(current(stamp)){busy=false;message(error.message);render();}}
        return;
      }
      try {if(result&&!['expired','cancelled'].includes(result.state))await api('/api/auth/registration/cancel',bound());}
      catch(error){if(current(stamp)&&error.status!==404){busy=false;message(error.message);render();return;}}
      if(current(stamp)){reset();await open(token,{resume:false});}
    }
    $('registration-change-email').addEventListener('click',restart);
    $('registration-restart').addEventListener('click',restart);
    $('registration-signin').addEventListener('click',()=>{closed();signIn();});
    methodChoice?.addEventListener('click',()=>{
      if(busy||completion||result?.state!=='details'||result.method!=='email')return;
      flow.method='email';flow.password_choice=true;save();render();$('registration-handle').focus();
    });
    methodsBack?.addEventListener('click',()=>{
      if(busy||completion)return;
      flow.password_choice=false;clearSecrets();save();render();focusDetails();
    });
    $('registration-github').addEventListener('click',async()=>{
      if(busy||!flow||!context().enabled||result?.state!=='details'||result.method!=='email')return;
      flow.method='github';flow.password_choice=false;clearSecrets();
      save();const stamp=begin();
      try{
        await startGitHub(bound(),()=>current(stamp)&&active());
      }catch(error){if(current(stamp)&&active())message(error.message);}
      finally{if(current(stamp)){busy=false;render();}}
    });
    function reset(){
      stop();epoch++;flow=result=completion=startRequest=resendRequest=null;busy=false;save();
      for(const id of ['registration-email-form','registration-code-form','registration-details-form'])$(id).reset();
      clearSecrets();
    }
    function closed(){
      // Explicitly leaving differs from a refresh: discard the saved proof.
      // A final Join may already have committed; never promise to undo it.
      const cancellation=flow&&!completion&&(result||startRequest)?bound():null;
      reset();
      if(cancellation)void api('/api/auth/registration/cancel',cancellation).catch(()=>{});
    }
    return {open,reset,closed,resumeGitHub:async (identifier,notice='')=>{
      const value=load();
      // A cancelled callback can remain in the URL after choosing password.
      // Resume the same browser-bound flow; the server checks its proof and
      // current method rather than relying on the saved UI choice.
      if(value?.flow_id!==identifier)throw new Error('Return to the tab where you started signup, or start again.');
      await open(value.token);
      if(notice&&active())message(notice);
    }};
  }};
})();
