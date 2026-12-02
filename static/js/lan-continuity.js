/* WAN loss does not stop LAN work. Never cache or queue private documents. */
(function(){'use strict';let notice,checking=false;
function show(lost){if(!notice){notice=document.createElement('div');notice.setAttribute('role','status');notice.style.cssText='display:none;position:fixed;bottom:18px;left:18px;right:18px;z-index:1100;padding:14px 18px;background:#fff5e7;border:1px solid #dfbe83;border-radius:8px;color:#73511d;font:14px system-ui;box-shadow:0 5px 25px #0001';notice.textContent='NDOH server connection lost. Reconnect to the local LAN before saving. Unsent changes are not saved automatically.';document.body.appendChild(notice);}notice.style.display=lost?'block':'none';}
async function check(){if(checking)return;checking=true;try{const response=await fetch('/health/live/',{cache:'no-store',credentials:'same-origin',signal:AbortSignal.timeout(4000)});show(!response.ok);}catch(_){show(true);}finally{checking=false;}}
window.addEventListener('online',check);window.addEventListener('offline',check);setInterval(check,30000);
})();
