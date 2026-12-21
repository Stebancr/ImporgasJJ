import os, json, hashlib, hmac, uuid, urllib.request, urllib.parse
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
SECRET = os.environ['MOCK_GATEWAY_SECRET']
results = {}
class Handler(BaseHTTPRequestHandler):
    def log_message(self, *args):
        pass
    def respond(self, data, status=200):
        raw=json.dumps(data).encode()
        self.send_response(status); self.send_header('Content-Type','application/json'); self.end_headers(); self.wfile.write(raw)
    def do_POST(self):
        raw=self.rfile.read(int(self.headers['Content-Length']))
        stamp=self.headers.get('X-WhatsApp-Gateway-Timestamp','')
        request_id=self.headers.get('X-WhatsApp-Gateway-Request-ID','')
        signature=hmac.new(SECRET.encode(),f'{stamp}.{request_id}.'.encode()+raw,hashlib.sha256).hexdigest()
        if not (hmac.compare_digest(signature,self.headers.get('X-WhatsApp-Gateway-Signature','')) and hmac.compare_digest(self.headers.get('Authorization',''),f'Bearer {SECRET}')):
            return self.respond({'detail':'Invalid mock authentication'},403)
        data=json.loads(raw)
        if self.path=='/internal/whatsapp/check-number/' and data.get('phone')=='573001112233':
            return self.respond({'status':'confirmed'})
        if self.path!='/internal/whatsapp/send/' or data.get('to')!='573001112233@s.whatsapp.net' or data.get('connection_id')!='annual-ci-mock':
            return self.respond({'detail':'Mock rejects any other recipient or path'},403)
        key=str(uuid.UUID(data['client_message_id']))
        if key in results:
            return self.respond(results[key])
        verified_pdf=False
        if data['type']=='document':
            parsed=urllib.parse.urlsplit(data['url'])
            if parsed.netloc!='annual-maintenance-flow-web:8000' or not parsed.path.startswith('/api/crm-chat/attachments/') or parsed.scheme!='http':
                return self.respond({'detail':'Invalid mock media origin'},403)
            # CI backend is served directly, so emulate Nginx stripping /api/.
            target=parsed._replace(path=parsed.path[4:]).geturl()
            with urllib.request.urlopen(target, timeout=10) as response:
                content=response.read()
                verified_pdf=content.startswith(b'%PDF-') and response.headers.get_content_type()=='application/pdf'
            if not verified_pdf:
                return self.respond({'detail':'Invalid PDF'},400)
        result={'external_message_id':str(uuid.uuid5(uuid.NAMESPACE_URL,key)), 'status':'sent'}
        results[key]=result
        print(json.dumps({'accepted':True,'type':data['type'],'pdf_verified':verified_pdf,'unique_count':len(results)}),flush=True)
        self.respond(result)
ThreadingHTTPServer(('0.0.0.0',3001),Handler).serve_forever()
