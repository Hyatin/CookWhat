"""Private loopback demo for the review-only CookWhat crop student."""
import argparse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from io import BytesIO
import json
from pathlib import Path
from threading import Lock
from time import perf_counter

import numpy as np
from PIL import Image, ImageOps

from backend.app.vision.providers.siglip2 import SiglipVision
from scripts.train_vision_crop_student import regions, sha

PAGE = """<!doctype html><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1">
<title>CookWhat 食材识别内测</title>
<style>body{font:17px system-ui;max-width:42rem;margin:2rem auto;padding:0 1rem}
button,input{font:inherit;margin:.3rem}.tag{padding:.35rem}li{margin:.5rem 0} output{display:block;margin:1rem 0}</style>
<h1>CookWhat 食材识别内测</h1>
<p>当前识别候选涵盖番茄、胡萝卜和面包。请检查候选，也可以手动添加其他食材。</p>
<label>选择食材照片 <input type="file" id="image" accept="image/jpeg,image/png,image/webp"></label>
<button id="detect">识别</button><output id="result" aria-live="polite"></output>
<ul id="list"></ul>
<label>手动添加 <input id="name" maxlength="60"></label><button id="add">添加</button>
<script>
const list=document.querySelector('#list'),status=document.querySelector('#result'),det=document.querySelector('#detect');
function add(name,confirmed){
const li=document.createElement('li'),toggle=document.createElement('input'),label=document.createElement('label');
toggle.type='checkbox';toggle.checked=confirmed;
label.append(toggle,document.createTextNode(' '+name));
const remove=document.createElement('button');remove.textContent='删除';remove.onclick=()=>li.remove();
li.append(label,remove);list.append(li);
}
document.querySelector('#add').onclick=()=>{
const field=document.querySelector('#name'),name=field.value.trim();
if(name){add(name,true);field.value='';}
};
det.onclick=async()=>{
 const file=document.querySelector('#image').files[0];if(!file){status.textContent='请先选择照片';return}
 det.disabled=true;status.textContent='正在识别…';
 try{
 const response=await fetch('/predict',{method:'POST',body:file});
 const data=await response.json();if(!response.ok)throw Error(data.error);
 for(const name of data.candidates)add(name,false);
 status.textContent=data.candidates.length?'请勾选正确候选，或手动补充。':'没有建议，请手动添加。';
 }catch(error){status.textContent=error.message;}finally{det.disabled=false;}
};
</script>"""


def predictor(weights, head):
    model = np.load(head, allow_pickle=False)
    if sha(weights)!=str(model["encoder_sha256"]):
        raise ValueError("Encoder hash mismatch")
    encoder=SiglipVision(weights,threads=2)
    weight,prototypes,classes=model["weight"],model["prototypes"],model["classes"]
    display={"tomato":"番茄","carrot":"胡萝卜","bread":"面包"}

    def predict(payload):
        start=perf_counter()
        with Image.open(BytesIO(payload),formats=["JPEG","PNG","WEBP"]) as opened:
            if opened.width*opened.height > 16_000_000 or getattr(opened,"is_animated",False):
                raise ValueError("图片尺寸或格式超限")
            image=ImageOps.exif_transpose(opened).convert("RGB")
        image.thumbnail((1280,1280))
        choices=set()
        for view,_ in regions(image):
            vec=encoder.embedding(view)
            index=int(np.argmax(weight@vec))
            if float(prototypes[index]@vec)>=.65:
                name=str(classes[index])
                choices.add(display.get(name,name))
        return {"candidates":sorted(choices),"seconds":round(perf_counter()-start,3)}

    return predict


def serve(args):
    predict=predictor(args.encoder,args.head)
    lock=Lock()

    class Handler(BaseHTTPRequestHandler):
        def send_body(self,code,body,content_type):
            self.send_response(code)
            self.send_header("Content-Type",content_type)
            self.send_header("Content-Length",str(len(body)))
            self.send_header("Cache-Control","no-store")
            self.end_headers()
            self.wfile.write(body)

        def reply(self,code,value):
            self.send_body(code,json.dumps(value,ensure_ascii=False).encode(),"application/json; charset=utf-8")

        def do_GET(self):
            if self.path!="/" or self.headers.get("Host") not in allowed:
                self.reply(404,{"error":"页面不存在"})
                return
            self.send_body(200,PAGE.encode(),"text/html; charset=utf-8")

        def do_POST(self):
            host=self.headers.get("Host")
            if self.path!="/predict" or host not in allowed or self.headers.get("Origin") not in (None,"http://"+host):
                self.reply(403,{"error":"此入口仅供本机试用"})
                return
            try:
                size=int(self.headers.get("Content-Length","0"))
            except ValueError:
                size=0
            if not 0<size<=6*1024*1024:
                self.reply(413,{"error":"请选择不超过 6 MiB 的图片"})
                return
            if not lock.acquire(blocking=False):
                self.reply(429,{"error":"正在处理另一张照片，请稍后再试"})
                return
            self.connection.settimeout(8)
            try:
                self.reply(200,predict(self.rfile.read(size)))
            except (OSError,ValueError,Image.DecompressionBombError):
                self.reply(400,{"error":"图片无法解码或尺寸超限"})
            finally:
                lock.release()

    allowed={f"{host}:{args.port}" for host in ("127.0.0.1","localhost")}
    with ThreadingHTTPServer(("127.0.0.1",args.port),Handler) as server:
        server.serve_forever()


if __name__=="__main__":
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument("encoder",type=Path)
    parser.add_argument("head",type=Path)
    parser.add_argument("--port",type=int,default=18297)
    serve(parser.parse_args())
