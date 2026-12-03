const assert=require('node:assert/strict');
const {createApp,flush}=require('./frontend-dom.cjs');
(async()=>{
 const app=await createApp({schemes:[],user:{id:'guide-reader',handle:'reader'},hash:'#propose'});
 assert.equal(app.requests.some(r=>r.url.pathname==='/api/protocol/proposal-guide'),false);
 app.$('#proposal-read-guide').click();await flush();
 assert.equal(app.location.hash,'#notebook?note=curated%3Aproposal-advice&from=propose');
 assert.equal(app.document.querySelector('#proposal-guide-dialog'),null);
 assert.equal(app.requests.filter(r=>r.options.method==='POST').length,0);
 console.log('PASS proposal guide opens the full note reader with a proposal return context');
})().catch(error=>{console.error(error);process.exitCode=1;});
