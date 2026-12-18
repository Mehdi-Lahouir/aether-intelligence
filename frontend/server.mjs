import {createServer, request} from 'node:http';
import {readFile} from 'node:fs/promises';

function proxy(hostname, port, req, res) {
  const upstream = request({hostname,port,path:req.url,method:req.method,
    headers: {...req.headers,host:hostname+':'+port}}, response=>{
      res.writeHead(response.statusCode,response.headers);
      response.pipe(res);
    });
  upstream.on('error',()=>{if(!res.headersSent)res.writeHead(502);res.end()});
  res.once('close',()=>upstream.destroy());
  req.pipe(upstream);
}

const types = {html:'text/html',css:'text/css',js:'text/javascript',woff2:'font/woff2'};
createServer(async(req,res)=>{
  if(req.url.startsWith('/api/v1/'))return proxy('api',8000,req,res);
  const name = req.url.split('?')[0];
  const file = name==='/' ? 'index.html' : name.slice(1);
  if(!/^(index\.html|app\.js|styles\.css|[a-zA-Z0-9._-]+\.woff2)$/.test(file)){
    res.writeHead(404);res.end();return;
  }
  try{
    const body = await readFile('dist/'+file);
    res.writeHead(200,{'Content-Type':types[file.split('.').pop()]+'; charset=utf-8',
      'X-Frame-Options':'DENY','Cache-Control':'no-store','Referrer-Policy':'no-referrer',
      'Content-Security-Policy':"default-src 'self'; connect-src 'self' http://localhost:8080; frame-src http://localhost:8080; img-src 'self' data:; style-src 'self' 'unsafe-inline'; base-uri 'none'"});
    res.end(body);
  }catch{res.writeHead(404);res.end()}
}).listen(4200,'0.0.0.0');

if(process.env.BROWSER_TEST==='1'){
  createServer((req,res)=>proxy('keycloak',8080,req,res)).listen(8080,'127.0.0.1');
}
