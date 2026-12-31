"""Opt-in Chat Completions adapter. The service and actions always remain local."""
import json
import os
from http.client import HTTPException
from dataclasses import asdict
from urllib import request, error, parse

from .domain import TOOLS, LABELS, TEXT, Turn, Service

PROMPT = """你是只读订单助手，只能查订单状态、物流进度和退款进度。
每轮只查一个订单，只使用真实工具结果。合法订单号是 OD 加四位数字，转成大写。
若有多个不同单号，返回 ambiguous。格式不对返回 invalid_id。无关问题、写入操作返回 unsupported。
只在最近一次成功查询后可省略单号，缺少时返回 need_id。用户只补充单号时沿用上次未完成的意图。
工具若超时，只能用相同参数重试一次；其他异常不重试，不得透露无权访问的订单信息。
不要编造订单号或结果。请求工具用原生 tool_calls，一次一个。最终回复只能输出一行合法 JSON。
成功时返回 {"code":"ok","answer":"ODxxxx 的对应查询结果"}，answer 必须含订单号和工具返回的原始 value，不夹带其他结果。
异常或需追问时返回 {"code":"相应状态码","answer":"该状态对应的固定回复"}。固定回复映射如下：
""" + json.dumps({k:v for k,v in TEXT.items() if k not in ("model_error","protocol_error")}, ensure_ascii=False)

SCHEMA = [{"type":"function", "function":{
    "name":n, "description":"查询"+LABELS[n],
    "parameters":{"type":"object","properties":{"order_id":{"type":"string","description":"OD 加四位数字"}},
                  "required":["order_id"],"additionalProperties":False}}} for n in TOOLS]


class ModelFailure(Exception):
    pass


class NoRedirect(request.HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        return None


class ChatAPI:
    def __init__(self, prefix="EVAL"):
        url = os.getenv(prefix + "_ENDPOINT","").strip()
        model = os.getenv(prefix + "_MODEL","").strip()
        parsed = parse.urlsplit(url)
        local = parsed.hostname in ("127.0.0.1","localhost","::1")
        if (not model or not parsed.hostname or parsed.username is not None or
            parsed.password is not None or parsed.query or parsed.fragment or
            (parsed.scheme != "https" and not (local and parsed.scheme=="http"))):
            raise ValueError("请配置对应的 MODEL 和完整 ENDPOINT；仅限 HTTPS 或本机 HTTP，不接受 URL 中的认证参数。")
        self.endpoint, self.model = url, model
        self.key = os.getenv(prefix + "_API_KEY","")
        self.opener = (request.build_opener(request.ProxyHandler({}), NoRedirect()) if local
                       else request.build_opener(NoRedirect()))

    def __call__(self, messages, *, tools=True):
        payload = {"model":self.model, "messages":messages, "tools":SCHEMA,
                   "tool_choice":"auto","temperature":0,"stream":False}
        if not tools:
            payload.pop("tools")
            payload.pop("tool_choice")
        headers = {"Content-Type":"application/json"}
        if self.key:
            headers["Authorization"] = "Bearer "+self.key
        try:
            req = request.Request(self.endpoint, data=json.dumps(payload).encode(), headers=headers)
            with self.opener.open(req, timeout=35) as response:
                body = json.loads(response.read(2_000_000))
        except error.HTTPError as exc:
            raise ModelFailure(f"HTTP {exc.code}") from None
        except (ValueError, OSError, error.URLError, EOFError, HTTPException, RecursionError) as exc:
            raise ModelFailure("请求或响应异常：" + type(exc).__name__) from None
        try:
            return body["choices"][0]["message"], body.get("usage") or {}
        except (KeyError,IndexError,TypeError,AttributeError):
            raise ModelFailure("缺少 choices/message") from None


class LLMAgent:
    def __init__(self, transport):
        self.send = transport
        self.history = [{"role":"system", "content":PROMPT}]

    def ask(self, text, fault="none"):
        service = Service(fault)
        usage = {}
        before = len(self.history)
        self.history.append({"role":"user","content":text})
        try:
            # At most 2 local tool executions + 1 final response.
            for step in range(3):
                msg, tokens = self.send(self.history)
                for key in ("prompt_tokens","completion_tokens","total_tokens"):
                    if type(tokens.get(key)) is int and tokens[key] >= 0:
                        usage[key] = usage.get(key,0)+tokens[key]
                calls = msg.get("tool_calls") or []
                if not calls:
                    reply = json.loads(msg["content"])
                    code, answer = reply["code"], reply["answer"]
                    if (code not in ({"ok", *TEXT} - {"model_error","protocol_error"})
                            or not isinstance(answer,str) or not answer.strip()):
                        raise ValueError
                    self.history.append({"role":"assistant","content":msg["content"]})
                    return Turn(code,answer,service.calls,f"完成 {step+1} 次模型请求",usage)
                if (step == 2 or not isinstance(calls, list) or len(calls) != 1
                        or calls[0].get("type") != "function"
                        or not isinstance(calls[0]["id"],str) or not calls[0]["id"].strip()):
                    raise ValueError
                call = calls[0]
                fn = call["function"]
                args = json.loads(fn["arguments"])
                if not isinstance(args,dict) or set(args) != {"order_id"}:
                    raise ValueError
                result = service.call(fn["name"],args["order_id"])
                self.history.append({"role":"assistant","content":None,"tool_calls":calls})
                self.history.append({"role":"tool","tool_call_id":call["id"],
                                     "content":json.dumps(asdict(result),ensure_ascii=False)})
        except ModelFailure as exc:
            code, detail = "model_error", str(exc)
        except (ValueError, KeyError, TypeError, IndexError, AttributeError, RecursionError):
            code, detail = "protocol_error", "请核对工具名、参数、调用上限和 JSON 格式"
        del self.history[before:]
        return Turn(code, TEXT[code],service.calls,detail,usage)
