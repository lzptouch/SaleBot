"""可嵌入 Web Widget 与邮件渠道 Webhook 端点。"""

from __future__ import annotations

from typing import Any

from fastapi import APIRouter, Header
from fastapi.responses import Response

from app.modules.service import service, widget
from app.shared.config import settings
from app.shared.errors import DomainError, ok

router = APIRouter(tags=["渠道接入"])

WIDGET_JS = r"""(function(){
  var s=document.currentScript||{}, key=s.getAttribute('data-key')||'salebot-demo-widget', prechatOn=s.getAttribute('data-prechat')!=='off', base=new URL(s.src).origin;
  var vid=localStorage.getItem('salebot_widget_vid');
  if(!vid){vid='v_'+Math.random().toString(36).slice(2,12)+Date.now().toString(36);localStorage.setItem('salebot_widget_vid',vid);}
  var box=document.createElement('div');
  box.style.cssText='position:fixed;right:20px;bottom:20px;z-index:9999;font-family:system-ui,sans-serif;';
  box.innerHTML='<button id="sbw-btn" style="border:0;border-radius:99px;background:linear-gradient(135deg,#2563eb,#4f46e5);color:#fff;padding:13px 20px;font-weight:600;cursor:pointer;box-shadow:0 8px 24px rgba(37,99,235,.35)">在线客服</button><div id="sbw-panel" style="display:none;width:340px;height:440px;background:#fff;border-radius:16px;box-shadow:0 16px 48px rgba(15,23,42,.2);overflow:hidden;flex-direction:column;margin-bottom:10px"><div style="background:#0f172a;color:#fff;padding:14px;font-weight:600">SaleBot 智能客服</div><div id="sbw-prechat" style="display:none;flex:1;flex-direction:column;gap:8px;padding:16px;font-size:13px"><div style="font-weight:600">咨询前请填写（选填）</div><input id="sbw-pn" placeholder="您的称呼" style="border:1px solid #e2e8f0;border-radius:8px;padding:9px;outline:none"><input id="sbw-pc" placeholder="联系方式（手机/邮箱）" style="border:1px solid #e2e8f0;border-radius:8px;padding:9px;outline:none"><input id="sbw-pt" placeholder="咨询主题" style="border:1px solid #e2e8f0;border-radius:8px;padding:9px;outline:none"><button id="sbw-start" style="border:0;border-radius:8px;background:#2563eb;color:#fff;padding:10px;cursor:pointer;font-weight:600">开始咨询</button></div><div id="sbw-chat" style="display:none;flex:1;flex-direction:column;min-height:0"><div id="sbw-msgs" style="flex:1;overflow:auto;padding:12px;font-size:13px;line-height:1.6"></div><div style="display:flex;border-top:1px solid #e2e8f0"><input id="sbw-in" placeholder="请输入问题..." style="flex:1;border:0;padding:12px;outline:none;font-size:13px"><button id="sbw-send" style="border:0;background:#2563eb;color:#fff;padding:0 16px;cursor:pointer">发送</button></div></div></div>';
  document.body.appendChild(box);
  var panel=box.querySelector('#sbw-panel'), preEl=box.querySelector('#sbw-prechat'), chatEl=box.querySelector('#sbw-chat'), msgs=box.querySelector('#sbw-msgs'), inp=box.querySelector('#sbw-in'), sid=null, token=null;
  function showChat(){preEl.style.display='none';chatEl.style.display='flex';}
  box.querySelector('#sbw-btn').onclick=function(){
    var opening=panel.style.display==='none';
    panel.style.display=opening?'flex':'none';
    if(opening&&prechatOn&&!sid&&!localStorage.getItem('sbw_session')){preEl.style.display='flex';chatEl.style.display='none';}
    else if(opening){showChat();}
  };
  function esc(t){var d=document.createElement('div');d.textContent=t;return d.innerHTML;}
  function add(role,text){msgs.innerHTML+='<div style="margin-bottom:8px;color:'+(role==='我'?'#2563eb':'#334155')+'"><b>'+role+'：</b>'+esc(text)+'</div>';msgs.scrollTop=msgs.scrollHeight;}
  async function ensure(profile){if(sid)return;var body={widget_key:key,visitor_id:vid};if(profile)body.profile=profile;await fetch(base+'/api/v1/widget/sessions',{method:'POST',headers:{'Content-Type':'application/json'},body:JSON.stringify(body)}).then(function(r){return r.json();}).then(function(b){if(b.code!==1)throw new Error(b.message);sid=b.data.session_id;token=b.data.guest_token;localStorage.setItem('sbw_session',sid);});}
  async function send(){var text=inp.value.trim();if(!text)return;inp.value='';add('我',text);try{await ensure();var r=await fetch(base+'/api/v1/widget/sessions/'+sid+'/messages',{method:'POST',headers:{'Content-Type':'application/json','X-Widget-Token':token},body:JSON.stringify({text:text})}).then(function(r){return r.json();});if(r.code!==1)throw new Error(r.message);add('SaleBot',(r.data.message&&r.data.message.content)||'正在为您转接人工客服');}catch(e){add('系统',e.message||'发送失败');}}
  box.querySelector('#sbw-start').onclick=function(){var profile={name:box.querySelector('#sbw-pn').value.trim(),contact:box.querySelector('#sbw-pc').value.trim(),topic:box.querySelector('#sbw-pt').value.trim()};showChat();void ensure(profile).then(function(){add('系统','已为您建立会话，请输入您的问题');});};
  box.querySelector('#sbw-send').onclick=send;
  inp.onkeydown=function(e){if(e.key==='Enter')send();};
})();
"""


@router.get("/widget.js", include_in_schema=False)
async def widget_script():
    return Response(WIDGET_JS, media_type="application/javascript")


@router.get("/widget-demo", include_in_schema=False)
async def widget_demo():
    html = """<!doctype html><html lang="zh-CN"><head><meta charset="utf-8"><title>SaleBot Widget 嵌入演示</title></head>
<body style="font-family:system-ui;padding:40px"><h1>第三方网站嵌入演示</h1><p>右下角为 SaleBot Web Widget 浮动客服入口。</p>
<script src="/widget.js" data-key="salebot-demo-widget"></script></body></html>"""
    return Response(html, media_type="text/html")


@router.post("/api/v1/widget/sessions")
async def create_widget_session(payload: dict[str, Any]):
    if payload.get("widget_key") != settings.widget_public_key:
        raise DomainError("FORBIDDEN", "Widget 公钥无效", 403)
    visitor_id = widget.validate_visitor_id(str(payload.get("visitor_id") or ""))
    account = await widget.get_or_create_guest(visitor_id, str(payload.get("display_name") or "网页访客"))
    session = await widget.get_or_create_channel_session(account, channel="widget")
    # W2-7 pre-chat 表单资料（可选）：收集一次后随会话携带，坐席侧可见
    prechat = widget.normalize_prechat_profile(payload.get("profile"))
    if prechat:
        await widget.attach_prechat_profile(session.id, prechat)
        session = await service.get_session(session.id)
    return ok({"session_id": session.id, "visitor_id": visitor_id, "guest_token": widget.issue_widget_token(visitor_id), "prechat": prechat or {}})


async def _widget_account(session_id: str, token: str):
    session = await service.get_session(session_id)
    if not session.account_id.startswith("acc_") or not token:
        raise DomainError("FORBIDDEN", "缺少访客令牌", 403)

    from app.bootstrap.models import Account
    from app.shared.db import SessionLocal


    async with SessionLocal() as db:
        account = await db.get(Account, session.account_id)
    if not account or not account.username.startswith("widget_"):
        raise DomainError("FORBIDDEN", "非 Widget 会话", 403)
    visitor_id = account.username.removeprefix("widget_")
    if not widget.verify_widget_token(token, visitor_id):
        raise DomainError("FORBIDDEN", "访客令牌无效或已过期", 403)
    return session, account


@router.get("/api/v1/widget/sessions/{session_id}/messages")
async def widget_messages(session_id: str, x_widget_token: str = Header(default="")):
    session, account = await _widget_account(session_id, x_widget_token)
    return ok(await service.session_messages(session.id, account))


@router.post("/api/v1/widget/sessions/{session_id}/messages")
async def widget_send_message(session_id: str, payload: dict[str, Any], x_widget_token: str = Header(default="")):
    session, account = await _widget_account(session_id, x_widget_token)
    result = await service.request_service_message(account, session.id, str(payload.get("text") or ""))
    return ok({"status": result.get("status"), "message": result.get("message"), "citations": result.get("citations", [])})


@router.post("/api/v1/webhooks/channels/email")
async def email_channel_webhook(payload: dict[str, Any], x_channel_token: str = Header(default="")):
    return ok(await widget.handle_inbound_email(payload, x_channel_token))
