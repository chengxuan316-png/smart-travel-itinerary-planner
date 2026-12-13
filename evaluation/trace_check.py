"""Loopback-only OTLP receiver for the isolated cross-service experiment."""
import gzip, time, threading
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from opentelemetry.proto.collector.trace.v1.trace_service_pb2 import ExportTraceServiceRequest
from opentelemetry.sdk.trace.export import SimpleSpanProcessor
from opentelemetry.exporter.otlp.proto.http.trace_exporter import OTLPSpanExporter
from app import telemetry

def attrs(span):
    return {a.key:a.value.string_value or a.value.int_value or a.value.bool_value for a in span.attributes}

class Collector:
    def __init__(self,stack,env):
        self.spans=[]
        self.seen=set()
        class Handler(BaseHTTPRequestHandler):
            def log_message(self,*args): pass
            def do_POST(handler):
                n=int(handler.headers.get('Content-Length',0))
                if handler.path!='/v1/traces' or not 0<n<=4_000_000:
                    return handler.send_error(400)
                raw=handler.rfile.read(n)
                if handler.headers.get('Content-Encoding')=='gzip':
                    raw=gzip.decompress(raw)
                message=ExportTraceServiceRequest.FromString(raw)
                for resource in message.resource_spans:
                    service=attrs(resource.resource).get('service.name')
                    for scope in resource.scope_spans:
                        self.spans.extend((service,s) for s in scope.spans)
                handler.send_response(200)
                handler.send_header('Content-Type','application/x-protobuf')
                handler.end_headers()
        server=ThreadingHTTPServer(('127.0.0.1',0),Handler)
        threading.Thread(target=server.serve_forever,daemon=True).start()
        stack.callback(server.server_close)
        stack.callback(server.shutdown)
        url=f'http://127.0.0.1:{server.server_port}/v1/traces'
        env.update(TRACING_EXPORT='true',TRACING_SAMPLING='1.0',OTEL_EXPORTER_OTLP_TRACES_ENDPOINT=url)
        telemetry.provider().add_span_processor(SimpleSpanProcessor(OTLPSpanExporter(endpoint=url,timeout=2)))

    def check(self,data,rows):
        trace=data['trace_id']
        ids=data['gateway_request_ids']
        for _ in range(60):
            spans=[(svc,s) for svc,s in self.spans if s.trace_id.hex()==trace]
            if sum(s.name=='gateway.settle' for _,s in spans)>=len(ids): break
            time.sleep(.2)
        calls=[(svc,s) for svc,s in spans if s.name=='llm.chat']
        tools=[dict(name=s.name,ms=round((s.end_time_unix_nano-s.start_time_unix_nano)/1e6,2),ok=attrs(s).get('tool.ok')) for _,s in spans if s.name.startswith('tool.')]
        rounds=[]
        for rid in ids:
            usage=next(row for row in rows if row['request_id']==rid)
            py=[(svc,s) for svc,s in calls if attrs(s).get('gateway.request_id')==rid]
            java=[s for svc,s in spans if py and svc!=py[0][0] and s.parent_span_id==py[0][1].span_id and attrs(s).get('gateway.request_id')==rid]
            a=attrs(py[0][1]) if py else {}
            match=all(a.get('gen_ai.usage.'+k+'_tokens')==usage[v+'_tokens'] for k,v in [('input','prompt'),('output','completion')])
            rounds.append(dict(linked=len(py)==len(java)==1,tokens_match=match,
                prompt=usage['prompt_tokens'],completion=usage['completion_tokens'],cost_micros=usage['cost_micros']))
        names=[s.name for _,s in spans]
        counts={k:names.count(k) for k in ('assistant.turn','llm.chat','gateway.quota.admit','gateway.upstream.attempt','gateway.settle')}
        ok=bool(ids) and trace not in self.seen and len(set(ids))==len(ids) and counts['assistant.turn']==1 and len(tools)==len(data['steps']) and all(counts[k]==len(ids) for k in ('llm.chat','gateway.quota.admit','gateway.settle')) and counts['gateway.upstream.attempt']==sum(row['attempts'] for row in rows) and all(r['linked'] and r['tokens_match'] for r in rounds)
        self.seen.add(trace)
        return dict(verified=ok,services=sorted({svc for svc,_ in spans}),counts=counts,tools=tools,per_round=rounds)
