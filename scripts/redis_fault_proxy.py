"""Acceptance-only RESP2 TCP gateway. Forwards actual Redis; never imported by app."""
import socket
import socketserver
import threading
from urllib.parse import urlsplit


def frame(stream):
    line=stream.readline()
    if not line:raise EOFError
    kind=line[:1];value=line[1:-2]
    if kind==b'*':
        pairs=[frame(stream) for _ in range(max(0,int(value)))]
        return line+b''.join(raw for raw,_ in pairs),[v for _,v in pairs]
    if kind==b'$' and int(value)>=0:
        data=stream.read(int(value)+2)
        if len(data)!=int(value)+2:raise EOFError
        return line+data,data[:-2]
    return line,value


class FaultProxy(socketserver.ThreadingTCPServer):
    allow_reuse_address=True
    daemon_threads=True

    def __init__(self, redis_url):
        endpoint=urlsplit(redis_url)
        self.upstream=(endpoint.hostname,endpoint.port or 6379)
        self.remaining_deletes=0;self.offline=False;self.failures=[];self.guard=threading.Lock()
        super().__init__(('127.0.0.1',0),Handler)

    def reject(self,command):
        with self.guard:
            failed=self.offline or (command=='DEL' and self.remaining_deletes>0)
            if failed:
                if command=='DEL' and self.remaining_deletes>0:self.remaining_deletes-=1
                self.failures.append(command)
            return failed


class Handler(socketserver.StreamRequestHandler):
    def handle(self):
        try:
            with socket.create_connection(self.server.upstream,timeout=3) as upstream:
                upstream.settimeout(5)
                with upstream.makefile('rb') as stream:
                    while True:
                        raw,args=frame(self.rfile)
                        command=args[0].decode().upper()
                        if self.server.reject(command):
                            self.wfile.write(b'-ERR acceptance-only TCP gateway injected failure\r\n');self.wfile.flush();continue
                        upstream.sendall(raw);response,_=frame(stream)
                        self.wfile.write(response);self.wfile.flush()
        except (EOFError,OSError):
            pass
