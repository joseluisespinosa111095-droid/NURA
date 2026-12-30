"""Private pilot with signed events, intercepted Graph requests and disposable businesses."""
from datetime import datetime, timedelta, timezone
import hashlib
from io import BytesIO
import json
import subprocess
from urllib.parse import quote
from zipfile import ZipFile

from imageio_ffmpeg import get_ffmpeg_exe
from openpyxl import Workbook
from PIL import Image
import pytest
import requests

from models import WhatsAppMedia, CommerceQuoteModel
from services import wa_files, wa_replies
from tests.test_commerce_delivery1 import d1_template_db, d1_env, _login
from tests.test_wa_inbox import ROOT, QUEUE, PHONE, CONTACT, setup, post, msg
from tests.test_wa_replies import channel, controlled_pilot, urls, payload, TOKEN


def picture():
    buf = BytesIO()
    Image.new("RGB",(12,8),"red").save(buf,"PNG")
    return buf.getvalue()


def headers(h, name="foto.png", **kw):
    return {**h, "X-Inbox-File":quote(json.dumps(dict(name=name, confirm=True, **kw))),
            "Content-Type":"application/octet-stream"}


def position(c, view):
    data = payload(c,view)
    return {k:data[k] for k in ("reply_to","last_id")}


@pytest.fixture
def graph(controlled_pilot, monkeypatch):
    uploads, sends, reads = [], [], []
    def response(body):
        res = requests.Response()
        res.status_code = 200
        res._content = body if isinstance(body,bytes) else json.dumps(body).encode()
        res._content_consumed = True
        return res
    def check(kw):
        assert not kw["allow_redirects"] and kw["headers"]["Authorization"] == "Bearer "+TOKEN
    def write(url, **kw):
        check(kw)
        if url.endswith("/123456/media"):
            uploads.append(kw["files"]["file"])
            return response({"id":"998877"})
        assert url.endswith("/123456/messages")
        sends.append(kw["json"])
        return response({"messages":[{"id":"wamid.out."+str(len(sends))}]})
    def read(url, **kw):
        check(kw)
        reads.append(url)
        if url.endswith("/87654"):
            assert kw["params"] == {"phone_number_id":"123456"}
            return response(dict(id="87654",url="https://lookaside.fbsbx.com/private",
                                 sha256=hashlib.sha256(picture()).hexdigest()))
        assert url=="https://lookaside.fbsbx.com/private"
        return response(picture())
    monkeypatch.setattr(requests,"post",write)
    monkeypatch.setattr(requests,"get",read)
    return uploads,sends,reads


def test_incoming_private_link_and_access(channel, graph, d1_env, monkeypatch):
    c,h,*_ = channel
    uploads,sends,reads = graph
    image = msg(type="image", image=dict(mime_type="image/png",id="87654",caption="Hola"))
    assert post(c,image,secret="bad").status_code==403
    assert post(c,dict(image,**{"from":"14155550124"})).is_success
    assert not reads
    assert post(c,image,image).is_success and len(reads)==2
    eid = c.get(QUEUE).json()["items"][0]["id"]
    path = QUEUE+"/"+str(eid)
    data = c.get(path+"/chat").json()
    media = data["messages"][0]["media"]
    assert "remote_id" not in json.dumps(data) and "lookaside" not in json.dumps(data)
    url = ROOT+"/media/"+media["id"]
    r = c.get(url)
    assert r.content == picture() and "no-store" in r.headers["cache-control"] and len(reads)==2
    other,_ = _login("ventas@clinicasur.mx")
    assert other.get(url).status_code==403
    with d1_env["SessionLocal"]() as db:
        row = db.query(WhatsAppMedia).one()
        assert row.tenant_id==d1_env["t_a"] and row.remote_id is None
    history = {k:data[k] for k in ("event_ids","last_reply")}
    opts = headers(h,history=history)
    assert c.post(path+"/media",headers=opts,content=picture()).json()["state"]=="accepted"
    assert c.post(path+"/media",headers=opts,content=picture()).status_code==409
    data = c.get(path+"/chat").json()
    history = {k:data[k] for k in ("event_ids","last_reply")}
    linked = c.post(path+"/link",headers=h,json=dict(CONTACT,contact_id=d1_env["cust_a_id"],history=history))
    assert linked.is_success,linked.text
    view,_ = urls(linked.json()["id"])
    assert [m["media"] for m in c.get(view).json()["messages"]]==[m["media"] for m in data["messages"]]
    assert len(uploads)==len(sends)==1 and sends[0]["to"]==PHONE
    monkeypatch.setenv("WA_INBOX_SEND","false")
    assert c.get(url).status_code==403 and "media" not in c.get(view).json()["messages"][0]


def test_attachment_limits_and_freshness(channel, graph, monkeypatch):
    c,h,link,*_ = channel
    uploads,sends,_ = graph
    view,api = urls(link(msg()))
    path = api+"/media"
    pos = position(c,view)
    assert c.post(path,content=picture(),headers=headers({},**pos)).status_code==403
    for meta in (dict(to=PHONE),dict(tenant_id=1),dict(name="bad.exe"),dict(name="a.docx")):
        assert c.post(path,content=picture(),headers=headers(h,**meta,**pos)).status_code==422
    assert c.post(path,content=b"not an image",headers=headers(h,**pos)).status_code==422
    assert c.post(path,content=b"x"*(wa_files.LIMIT+1),headers=headers(h,**pos)).status_code==413
    with monkeypatch.context() as ctx:
        later=wa_replies.now()+timedelta(hours=24)
        ctx.setattr(wa_replies,"now",lambda:later)
        assert c.post(path,content=picture(),headers=headers(h,**pos)).status_code==409
    assert not uploads
    assert c.post(path,content=picture(),headers=headers(h,**pos)).json()["state"]=="accepted"
    assert c.post(path,content=picture(),headers=headers(h,**pos)).status_code==409
    assert sends[0]["image"]=={"id":"998877"} and sends[0]["to"]==PHONE
    item = c.get(view).json()["messages"][-1]
    assert c.get(ROOT+"/media/"+item["media"]["id"]).content==picture()
    old=requests.post
    def stop(url,**kw):
        res=old(url,**kw)
        assert post(c,msg("wamid.baja",text={"body":"STOP"})).is_success
        return res
    monkeypatch.setattr(requests,"post",stop)
    assert c.post(path,content=picture(),headers=headers(h,**position(c,view))).status_code==409
    assert len(uploads)==2 and len(sends)==1


def test_quote_scoped_preview_and_send(channel, graph, d1_env):
    c,h,link,*_ = channel
    uploads,sends,_ = graph
    view,api=urls(link(msg()))
    data=dict(customer_id=d1_env["cust_a_id"],notes="PRIVADO",customer_terms="Entrega",
              next_action_at=datetime.now(timezone.utc).isoformat(),
              items=[dict(description="Servicio",quantity=1,unit_price=12)])
    res=c.post("/api/commerce/quotes",json=data,headers=h)
    assert res.is_success,res.text
    key=res.json()["id"]
    url=api+"/quotes"
    pos=position(c,view)
    assert [q["id"] for q in c.get(url,params=pos).json()["items"]]==[key]
    assert c.get(url,params=dict(pos,quote_id=key+99)).status_code==404
    res=c.get(url,params=dict(pos,quote_id=key))
    assert res.content.startswith(b"%PDF-")
    params=dict(pos,quote_id=key,version=res.headers["X-Quote-Version"],confirm=True)
    with d1_env["SessionLocal"]() as db:
        db.get(CommerceQuoteModel,key).customer_terms="Cambió"
        db.commit()
    assert c.post(url,json=params,headers=h).status_code==409 and not uploads
    params["version"]=c.get(url,params=dict(pos,quote_id=key)).headers["X-Quote-Version"]
    assert c.post(url,json=params,headers=h).json()["state"]=="accepted"
    assert uploads[0][1].startswith(b"%PDF-") and sends[0]["document"]["filename"].endswith(".pdf")


def test_office_preview():
    doc=BytesIO()
    with ZipFile(doc,"w") as z:
        z.writestr("[Content_Types].xml","<Types/>")
        z.writestr("word/document.xml","<doc><p><t>Hola</t></p></doc>")
    sheet=BytesIO()
    book=Workbook()
    book.active.append(["Total",12])
    book.save(sheet)
    for name,data,label in (("a.docx",doc,"Hola"),("a.xlsx",sheet,"Total | 12")):
        file=wa_files.normalize(name,data.getvalue())
        assert file.kind=="document" and label in wa_files.office(file.data,name.split(".")[1])


def test_voice_and_video(channel,graph,tmp_path):
    c,h,link,*_=channel
    uploads,sends,_=graph
    view,api=urls(link(msg()))
    for ext,signal,kind in (("webm","sine=duration=0.25","audio"),("m4a","sine=duration=0.25","audio"),
                            ("mov","color=red:s=80x60:d=0.25","video")):
        name="prueba."+ext
        src=tmp_path/name
        subprocess.run([get_ffmpeg_exe(),"-v","error","-f","lavfi","-i",signal,str(src)],check=True)
        res=c.post(api+"/media",content=src.read_bytes(),
                   headers=headers(h,name,voice=kind=="audio",**position(c,view)))
        assert res.is_success,res.text
        assert sends[-1]["type"]==kind
        if kind=="audio":
            assert sends[-1]["audio"]["voice"] and b"OpusHead" in uploads[-1][1]
            media=c.get(view).json()["messages"][-1]["media"]
            assert c.get(ROOT+"/media/"+media["id"]+"?preview=true").headers["content-type"]=="audio/mp4"
        else:
            assert uploads[-1][2]=="video/mp4" and b"avc1" in uploads[-1][1]


@pytest.mark.parametrize("width",[390,1280])
def test_media_in_chat(width):
    from tests.test_broker_frontend import _run_cdp_eval
    checks=_run_cdp_eval("""(async()=>{
        const get=s=>document.querySelector(s),click=s=>get(s).click();
        async function wait(test){
            for(let i=0;i<150;i++){
                if(test())return;
                await new Promise(r=>setTimeout(r,20));
            }
            throw Error('timeout '+test);
        }
        await new Promise(r=>setTimeout(r,150));
        currentUser={role:'OWNER_ADMIN',enabled_modules:['CORE','COMMERCE'],full_name:'Test'};
        document.cookie='csrf_token=demo; path=/';
        NuraI18n.currentLang='es';
        get('#auth-view').classList.add('hidden');
        get('#app-view').classList.remove('hidden');
        const person={kind:'customer',id:42,name:'Ana Test',state:'ACTIVE'};
        const created=new Date().toISOString(),sent=[],check={};
        const item={id:21,channel:'whatsapp',name:person.name,preview:'Foto',state:'open',updated:created};
        const png=Uint8Array.from(atob('iVBORw0KGgoAAAANSUhEUgAAAAIAAAACCAIAAAD91JpzAAAAFklEQVR4nGP8z8DAwMDAxMDAwMDAAAANHQEDasKb6QAAAABJRU5ErkJggg=='),ch=>ch.charCodeAt(0));
        const incoming={id:13,body:'Foto',author:'Ana',created,direction:'incoming',source:'whatsapp_cloud',
                        media:{id:'uuid',kind:'image',name:'Foto.png',mime:'image/png'}};
        const wa={chat:true,reply_to:13,until:new Date(Date.now()+3600000).toISOString(),hint:'•••• 1111'};
        const base='/api/inbox/whatsapp/threads/21';
        window.fetch=async(url,opts={})=>{
            if(opts.method==='POST'){
                sent.push([url,opts]);
                if(sent.length===3)return Response.json({id:21,state:'failed',meta_error_code:131030});
                return Response.json({id:21,state:'accepted'});
            }
            if(url==='/api/inbox/threads/21')return Response.json({...item,messages:[incoming],person,whatsapp:wa});
            if(url.endsWith('/media/uuid'))return new Response(new Blob([png],{type:'image/png'}));
            if(url.includes('quote_id='))return new Response(new Blob(['%PDF-'],{type:'application/pdf'}),
                {headers:{'X-Quote-Version':'version'}});
            if(url.includes('/quotes?'))return Response.json({items:[{id:8,number:'Q8',amount:12,status:'quoted'}]});
            if(url.endsWith('/templates'))return Response.json({items:[],business:'Test'});
            return Response.json({items:[item]});
        };
        applyShellMode(false,currentUser);
        switchTab('inbox');
        await wait(()=>get('button[data-thread]'));
        click('button[data-thread]');
        await wait(()=>get('#ib-wa-text'));
        click('.ib-attachment');
        await wait(()=>get('#ib-media img'));
        check.preview=get('#ib-media img').src.startsWith('blob:');
        const close=()=>click('#ib-media button');
        close();
        const draft=get('#ib-wa-text');draft.value='Borrador';
        click('#ib-plus');click('#ib-file');
        const input=get('#ib-media input'),dt=new DataTransfer();
        dt.items.add(new File([png],'foto.png',{type:'image/png'}));
        Object.defineProperty(input,'files',{value:dt.files});
        input.dispatchEvent(new Event('change'));
        check.review=!sent.length&&!get('#ib-media-send').hidden&&get('#ib-media').scrollWidth<=get('#ib-media').clientWidth+2;
        click('#ib-media-send');
        await wait(()=>!get('#ib-media'));
        const meta=JSON.parse(decodeURIComponent(sent[0][1].headers['X-Inbox-File']));
        check.upload=sent[0][0]===base+'/media'&&sent[0][1].body instanceof Blob&&meta.last_id===13&&meta.confirm;
        let stopped=false;
        Object.defineProperty(navigator,'mediaDevices',{value:{getUserMedia:async()=>({
            getTracks:()=>[{stop:()=>stopped=true}]})}});
        window.MediaRecorder=class{
            static isTypeSupported(s){return s==='audio/mp4'}
            start(){this.state='recording'}
            stop(){this.state='inactive';this.ondataavailable({data:new Blob(['test'])});this.onstop();}
        };
        click('#ib-plus');click('#ib-voice');
        await wait(()=>get('#ib-media [role=status]').textContent.includes('Grabando'));
        get('#ib-media').querySelectorAll('button')[1].click();
        check.voice=stopped&&!!get('#ib-media audio')&&sent.length===1;
        close();
        click('#ib-plus');click('#ib-quotes');
        await wait(()=>get('#ib-media select'));
        const select=get('#ib-media select');select.value='8';select.dispatchEvent(new Event('change'));
        await wait(()=>get('#ib-media iframe'));
        click('#ib-media-send');
        await wait(()=>!get('#ib-media'));
        check.quote=sent.length===2&&sent[1][0]===base+'/quotes'&&JSON.parse(sent[1][1].body).quote_id===8;
        check.draft=draft===get('#ib-wa-text')&&draft.value==='Borrador';
        click('#ib-plus');click('#ib-file');
        const again=get('#ib-media input');
        Object.defineProperty(again,'files',{value:dt.files});
        again.dispatchEvent(new Event('change'));
        click('#ib-media-send');
        await wait(()=>get('#ib-media [role=status]')?.textContent.includes('131030'));
        get('#ib-media img').dispatchEvent(new Event('error'));
        check.failure=sent.length===3&&get('#ib-media-send').hidden&&
            get('#ib-media [role=status]').textContent.includes('destinatario');
        close();
        return check;
    })()""",viewport_width=width)
    assert len(checks)==7 and all(checks.values()),checks


def test_direct_webhook_call_preserves_positional_contract(setup, d1_env):
    from routers.wa_inbox import webhook
    (c,_),_ = setup
    body = dict(messaging_product="whatsapp",metadata=dict(phone_number_id="123456"),messages=[msg()])
    event = dict(entry=[dict(id="654321",changes=[dict(field="messages",value=body)])])
    with d1_env["SessionLocal"]() as db:
        assert webhook(event, db)=={"ok":True}
        assert webhook(event, db)=={"ok":True}
    assert len(c.get(QUEUE).json()["items"])==1


@pytest.mark.parametrize("stage", ["upload", "send"])
def test_photo_rejection_only_numeric_code(channel, graph, monkeypatch, caplog, stage):
    c,h,link,*_=channel
    view,api=urls(link(msg()))
    original=requests.post
    calls=[]
    def reject(url,**kwargs):
        calls.append(url.rsplit("/",1)[-1])
        if stage=="send" and url.endswith("/media"):
            return original(url,**kwargs)
        res=requests.Response()
        res.status_code=400
        res._content=json.dumps({"error":{"message":"private-error-data","code":131030,
                                         "error_data":{"details":"private-phone-data"}}}).encode()
        return res
    monkeypatch.setattr(requests,"post",reject)
    res=c.post(api+"/media",headers=headers(h,**position(c,view)),content=picture())
    history=c.get(view)
    assert "private-" not in res.text+history.text+caplog.text
    assert "meta_code=131030" in caplog.text
    if stage=="upload":
        assert calls==["media"] and res.status_code==502
        assert res.json()["detail"]=={"meta_error_code":131030}
        assert len(history.json()["messages"])==1
    else:
        assert calls==["media","messages"] and res.json()["state"]=="failed"
        assert res.json()["meta_error_code"]==131030
        assert history.json()["messages"][-1]["meta_error_code"]==131030
        monkeypatch.setenv("WA_INBOX_SEND","false")
        assert "meta_error_code" not in c.get(view).text


def test_receipt_failure_survives_link_and_clears_on_delivery(channel, graph, d1_env):
    c,h,*_=channel
    assert post(c,msg()).is_success
    path=QUEUE+"/"+str(c.get(QUEUE).json()["items"][0]["id"])
    def history():
        data=c.get(path+"/chat").json()
        return {k:data[k] for k in ("event_ids","last_reply")}
    res=c.post(path+"/media",headers=headers(h,history=history()),content=picture())
    assert res.json()["state"]=="accepted"
    status=dict(id="wamid.out.1",status="failed",errors=[{"code":131053,"message":"private-raw"}])
    assert post(c,statuses=[dict(status,recipient_id="14155550123")]).is_success
    assert "meta_error_code" not in c.get(path+"/chat").text
    assert post(c,statuses=[dict(status,recipient_id=PHONE)]).is_success
    private=c.get(path+"/chat")
    assert private.json()["messages"][-1]["meta_error_code"]==131053 and "private-raw" not in private.text
    linked=c.post(path+"/link",headers=h,json=dict(CONTACT,contact_id=d1_env["cust_a_id"],history=history()))
    view,_=urls(linked.json()["id"])
    assert c.get(view).json()["messages"][-1]["meta_error_code"]==131053
    assert post(c,statuses=[dict(id="wamid.out.1",status="delivered",recipient_id=PHONE)]).is_success
    last=c.get(view).json()["messages"][-1]
    assert last["delivery"]=="delivered" and "meta_error_code" not in last
