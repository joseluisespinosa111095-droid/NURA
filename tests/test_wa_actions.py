"""Conversation controls with intercepted provider requests only."""
from datetime import timedelta
from io import BytesIO
import time

from PIL import Image
import pytest

from models import WhatsAppInboxEvent
from services import wa_replies
from tests.test_commerce_delivery1 import d1_template_db, d1_env, _login
from tests.test_inbox_team import workers, log, LIST
from tests.test_wa_inbox import ROOT, QUEUE, PHONE, setup, post, msg
from tests.test_wa_replies import channel, controlled_pilot, urls, payload
from tests.test_wa_media import graph, position, headers, picture


def test_personal_search_and_pin(d1_env, workers):
    c, h = _login("ventas@tallernorte.mx")
    a, ah = _login("team0@tallernorte.mx")
    other, oh = _login("ventas@clinicasur.mx")
    view = log(c, h, d1_env)
    later = log(c, h, d1_env, channel="instagram")
    last = c.get(view).json()["messages"][-1]["id"]
    data = dict(last_id=last)
    for client, token in ((c, h), (a, ah)):
        assert client.post(view+"/read", headers=token, json=data).is_success
    for action in ("pin", "unread"):
        request = dict(data, action=action)
        assert other.post(view+"/personal", headers=oh, json=request).status_code == 404
        assert c.post(view+"/personal", headers=h, json=request).is_success
    assert c.get(LIST).json()["items"][0]["pinned"]
    assert c.get(view).json()["unread"] == 1
    assert not a.get(view).json()["pinned"] and a.get(view).json()["unread"] == 0
    assert c.post(view+"/personal", headers=h, json=dict(data, action="unpin")).is_success
    assert c.get(LIST).json()["items"][0]["id"] == c.get(later).json()["id"]
    assert other.post(view+"/search", headers=oh, json=dict(term="prueba")).status_code == 404
    for term, count in (("PRUEBA", 1), ("%", 0), ("_", 0)):
        r = c.post(view+"/search", headers=h, json=dict(term=term))
        assert "no-store" in r.headers["cache-control"] and len(r.json()["items"]) == count


def test_quote_and_reactions(channel, graph, controlled_pilot):
    c, h, link, *_ = channel
    _, sent, _ = graph
    view, api = urls(link(msg()))
    original = c.get(view).json()["whatsapp"]
    link(msg("wamid.new", timestamp=str(int(time.time())-5)))
    def send(**kwargs):
        return c.post(api+"/action", headers=h, json=dict(position(c,view), confirm=True, **kwargs))
    mid = original["reply_to"]
    assert send(message_id=mid, body="Sí").json()["state"] == "accepted"
    assert sent[0]["context"] == {"message_id":"wamid.1"} and sent[0]["to"] == PHONE
    assert "Prueba" in c.get(view).json()["messages"][-1]["quote"]
    assert send(message_id=mid, emoji="👍").is_success
    assert sent[-1]["reaction"] == {"message_id":"wamid.1", "emoji":"👍"}
    assert send(message_id=mid, emoji="oops").status_code == 422
    assert send(message_id=mid, emoji="👍", body="x").status_code == 422
    assert send(message_id=position(c,view)["last_id"], body="no").status_code == 409
    assert len(sent) == 2
    def react(uid, offset, emoji, number=PHONE):
        r = msg(uid, type="reaction", timestamp=str(int(time.time())+offset),
                reaction=dict(message_id="wamid.out.1", emoji=emoji))
        r["from"] = number
        assert post(c,r).is_success
        return c.get(view).json()["messages"][-2].get("peer_reaction")
    until = c.get(view).json()["whatsapp"]["until"]
    assert not react("other", -4, "👍", controlled_pilot["test_senders"][1])
    assert react("right", -3, "❤️") == "❤️"
    assert not react("remove", -1, "")
    assert not react("late", -5, "👍")
    assert c.get(view).json()["whatsapp"]["until"] == until
    assert not c.get(QUEUE).json()["items"]


@pytest.mark.parametrize("kind", ["text", "photo", "quote", "reaction"])
def test_manual_retry_only_once(channel, graph, monkeypatch, kind):
    c, h, link, *_ = channel
    view, api = urls(link(msg()))
    calls = []
    def reject(cfg, data):
        calls.append(data)
        return "failed", None, 10
    monkeypatch.setattr(wa_replies, "submit", reject)
    if kind == "photo":
        result = c.post(api+"/media", content=picture(), headers=headers(h, **position(c, view)))
        media = c.get(view).json()["messages"][-1]["media"]
        img = c.get(ROOT+"/media/"+media["id"]+"?preview=true")
        assert Image.open(BytesIO(img.content)).format == "JPEG" and "no-store" in img.headers["cache-control"]
    elif kind == "text":
        result = c.post(api+"/reply", headers=h, json=dict(payload(c, view), chat=True))
    else:
        params = dict(emoji="👍") if kind == "reaction" else dict(body="Respuesta")
        result = c.post(api+"/action", headers=h, json=dict(position(c,view), confirm=True,
                        message_id=position(c,view)["reply_to"], **params))
    assert result.json()["state"] == "failed"
    assert c.get(view).json()["messages"][-1]["retryable"]
    data = dict(position(c,view), confirm=True)
    assert c.post(api+"/retry", headers=h, json=dict(data, confirm=False)).status_code == 403
    assert c.post(api+"/retry", headers=h, json=data).json()["state"] == "failed"
    assert c.post(api+"/retry", headers=h, json=data).status_code == 409
    assert c.post(api+"/retry", headers=h, json=dict(position(c,view),confirm=True)).status_code == 409
    assert len(calls) == 2
    assert calls[0].pop("biz_opaque_callback_data") != calls[1].pop("biz_opaque_callback_data")
    assert calls[0] == calls[1]


def test_no_retry_for_receipt_or_expired_action(channel, graph, d1_env):
    c, h, link, *_ = channel
    view, api = urls(link(msg()))
    assert c.post(api+"/reply", headers=h, json=dict(payload(c,view), chat=True)).is_success
    assert post(c, statuses=[dict(id="wamid.out.1",recipient_id=PHONE,status="failed")]).is_success
    data = dict(position(c,view), confirm=True)
    assert c.post(api+"/retry", headers=h, json=data).status_code == 409
    with d1_env["SessionLocal"]() as db:
        db.query(WhatsAppInboxEvent).one().created = wa_replies.now() - timedelta(hours=24)
        db.commit()
    assert c.post(api+"/action", headers=h, json=dict(data, message_id=data["reply_to"],emoji="👍")).status_code == 409
    assert len(graph[1]) == 1


@pytest.mark.parametrize("width", [390, 1280])
def test_browser_message_controls(width, channel, graph, monkeypatch):
    from tests.test_broker_frontend import _run_cdp_eval
    result = _run_cdp_eval("""(async()=>{
        const get=s=>document.querySelector(s), click=s=>get(s).click();
        async function wait(fn){
            for(let i=0;i<200;i++){
                if(fn())return;
                await new Promise(r=>setTimeout(r,20));
            }
            throw Error('Timed out '+fn);
        }
        await new Promise(r=>setTimeout(r,150));
        currentUser={id:7,tenant_id:1,role:'OWNER_ADMIN',enabled_modules:['CORE'],full_name:'Test'};
        document.cookie='csrf_token=demo; path=/';
        NuraI18n.currentLang='es';
        get('#auth-view').classList.add('hidden');get('#app-view').classList.remove('hidden');
        const created=new Date().toISOString(),writes=[],check={};
        const person={kind:'customer',id:42,name:'Ana Test',state:'ACTIVE'};
        const item={id:21,channel:'whatsapp',name:person.name,preview:'Hola',state:'open',updated:created};
        const messages=[{id:13,body:'Hola <b>texto</b>',created,direction:'incoming',source:'whatsapp_cloud',
            media:{id:'file',name:'foto.png',kind:'image',mime:'image/png'}}];
        const wa={chat:true,reply_to:13,until:new Date(Date.now()+3600000).toISOString(),hint:'•••• 1111'};
        window.fetch=async(url,opts={})=>{
            if(url.endsWith('/templates'))return Response.json({items:[]});
            if(url.endsWith('/threads/21'))return Response.json({...item,messages,person,whatsapp:wa});
            if(url.endsWith('/media/file?preview=true')){
                const png=Uint8Array.from(atob('iVBORw0KGgoAAAANSUhEUgAAAAIAAAACCAIAAAD91JpzAAAAFklEQVR4nGP8z8DAwMDAxMDAwMDAAAANHQEDasKb6QAAAABJRU5ErkJggg=='),ch=>ch.charCodeAt(0));
                return new Response(png,{headers:{'Content-Type':'image/png'}});
            }
            if(url.endsWith('/search'))return Response.json({items:[messages[0]]});
            if(url.endsWith('/personal')){item.pinned=true;return Response.json({id:21});}
            if(opts.method==='POST'){
                const data=JSON.parse(opts.body);writes.push({url,data});
                messages.push({id:13+writes.length,body:data.body||data.emoji||'Hola',created,
                    quote:messages[0].body,direction:'outgoing',delivery:'failed',retryable:true});
                return Response.json({id:21,state:'failed'});
            }
            return Response.json({items:[item]});
        };
        applyShellMode(false,currentUser);switchTab('inbox');
        await wait(()=>get('button[data-thread]'));click('button[data-thread]');
        await wait(()=>get('.ib-thumb')?.naturalWidth);
        check.clock=get('.ib-window').textContent.includes('min');
        check.layout=get('.ib-log').scrollWidth<=get('.ib-log').clientWidth+1&&get('.ib-context').offsetWidth>=40;
        click('.ib-context');click('.ib-choose-quote');
        const editor=get('#ib-wa-text');editor.value='Con cita';editor.dispatchEvent(new Event('input'));
        check.safe=!writes.length&&!get('.ib-selected b')&&!get('.ib-selected').hidden;
        click('#ib-wa-send');await wait(()=>get('.ib-retry'));
        check.quote=writes[0].data.message_id===13&&writes[0].url.endsWith('/action')&&!get('blockquote b');
        click('.ib-retry');check.confirm=writes.length===1;click('#ib-message-action .ib-primary');
        await wait(()=>get('[data-message="15"]'));
        check.retry=writes[1].url.endsWith('/retry')&&writes[1].data.last_id===14;
        click('.ib-context');click('.ib-emojis button');
        check.stage=writes.length===2;
        click('#ib-message-action .ib-primary');await wait(()=>get('[data-message="16"]'));
        check.reaction=writes.length===3&&writes[2].data.emoji==='👍';
        click('.ib-more summary');click('#ib-find-text');
        get('#ib-search-chat input').value='Hola';click('#ib-search-chat button');
        await wait(()=>get('#ib-results mark'));
        check.search=!get('#ib-results b')&&get('#ib-results mark').textContent==='Hola';
        click('#ib-close');click('.ib-more summary');click('#ib-pin');
        await wait(()=>get('button[data-pin=true]'));
        check.pin=writes.length===3;
        editor.value='Sin cita';editor.dispatchEvent(new Event('input'));
        click('#ib-wa-send');await wait(()=>get('[data-message="17"]'));
        return {check,writes};
    })()""",viewport_width=width)
    assert len(result["check"]) == 10 and all(result["check"].values()), result

    # Replay the browser's JSON through the real routes, mapping only the
    # synthetic thread and message IDs. The first rejection enables one retry.
    c, h, link, *_ = channel
    thread = link(msg())
    view, api = urls(thread)
    original = position(c, view)["reply_to"]
    assert len(result["writes"]) == 4
    for i, request in enumerate(result["writes"]):
        data = request["data"]
        assert data["last_id"] == 13 + i and data["reply_to"] == 13
        data.update(position(c, view))
        if "message_id" in data:
            assert data["message_id"] == 13
            data["message_id"] = original
        path = request["url"].replace("/threads/21/", f"/threads/{thread}/")
        assert path == api + ["/action", "/retry", "/action", "/reply"][i]
        with monkeypatch.context() as patch:
            if i == 0:
                patch.setattr(wa_replies, "submit", lambda *_: ("failed", None, 10))
            res = c.post(path, headers=h, json=data)
        assert res.is_success, res.text
        assert res.json()["state"] == ("failed" if i == 0 else "accepted")
    quoted, reaction, normal = graph[1]
    assert quoted["context"]["message_id"] == reaction["reaction"]["message_id"] == "wamid.1"
    assert quoted["text"]["body"] == "Con cita"
    assert normal["text"]["body"] == "Sin cita" and "context" not in normal
