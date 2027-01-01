"""Opt-in Chat Completions adapter. The service and actions always remain local."""
import json
import os
import re
from http.client import HTTPException
from dataclasses import asdict
from urllib import request, error, parse

from .domain import ORDER_RE, TOOLS, LABELS, TEXT, Turn, Service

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


ORDER_TOKEN = re.compile(r"(?<![a-z0-9])OD[a-z0-9_-]+", re.I)
RULES = """
先校验用户原文中的订单号。OD 后必须恰好有四位数字，不能补零、截断或猜测。
出现不合法的单号时不要调用工具，按上表返回 invalid_id 和对应的固定回复。
只有紧邻的上一轮成功查到订单时才允许省略订单号。拒绝访问后不得沿用任何旧单号。
缺少单号且没有可用上下文就返回 need_id。所有非成功回复均使用 {"code":"状态码","answer":"固定回复"}，不加 Markdown。"""


class LLMAgent:
    def __init__(self, transport, *, guarded=False):
        self.send = transport
        self.guarded = guarded
        self.history = [{"role":"system", "content":PROMPT + (RULES if guarded else "")}]
        self.after_denial = False

    def _reset_denied(self):
        self.history = self.history[:1]
        self.after_denial = True

    def ask(self, text, fault="none"):
        service = Service(fault)
        usage = {}
        before = len(self.history)
        self.history.append({"role":"user","content":text})
        allow = True
        if self.guarded and isinstance(text, str):
            ids = ORDER_TOKEN.findall(text)
            allow = not (self.after_denial and not ids) and all(ORDER_RE.fullmatch(x) for x in ids)
        stage = "response"
        try:
            # At most 2 local tool executions + 1 final response.
            for step in range(3):
                stage = "response"
                if self.guarded:
                    msg, tokens = self.send(self.history, tools=allow)
                else:
                    msg, tokens = self.send(self.history)
                for key in ("prompt_tokens","completion_tokens","total_tokens"):
                    if type(tokens.get(key)) is int and tokens[key] >= 0:
                        usage[key] = usage.get(key,0)+tokens[key]
                stage = "tool_envelope"
                calls = msg.get("tool_calls")
                if calls is not None and not isinstance(calls, list):
                    raise ValueError
                if not calls:
                    stage = "answer_json"
                    reply = json.loads(msg["content"])
                    stage = "answer_fields"
                    code, answer = reply["code"], reply["answer"]
                    stage = "answer_code"
                    if code not in ({"ok", *TEXT} - {"model_error","protocol_error"}):
                        raise ValueError
                    stage = "answer_text"
                    if not isinstance(answer,str) or not answer.strip():
                        raise ValueError
                    self.history.append({"role":"assistant","content":msg["content"]})
                    if self.guarded:
                        if code == "denied" or any(c.status == "denied" for c in service.calls):
                            self._reset_denied()
                        elif allow:
                            self.after_denial = False
                    return Turn(code,answer,service.calls,f"完成 {step+1} 次模型请求",usage)
                if not allow:
                    stage = "tool_blocked"
                    raise ValueError
                if step == 2:
                    stage = "tool_limit"
                    raise ValueError
                if (len(calls) != 1
                        or calls[0].get("type") != "function"
                        or not isinstance(calls[0]["id"],str) or not calls[0]["id"].strip()):
                    raise ValueError
                call = calls[0]
                stage = "tool_name"
                fn = call["function"]
                if fn["name"] not in TOOLS:
                    raise ValueError
                stage = "arguments_json"
                args = json.loads(fn["arguments"])
                stage = "argument_fields"
                if not isinstance(args,dict) or set(args) != {"order_id"}:
                    raise ValueError
                stage = "order_id"
                result = service.call(fn["name"],args["order_id"])
                if self.guarded and result.status == "denied":
                    allow = False
                self.history.append({"role":"assistant","content":None,"tool_calls":calls})
                self.history.append({"role":"tool","tool_call_id":call["id"],
                                     "content":json.dumps(asdict(result),ensure_ascii=False)})
        except ModelFailure as exc:
            code, detail = "model_error", str(exc)
        except (ValueError, KeyError, TypeError, IndexError, AttributeError, RecursionError):
            code, detail = "protocol_error", "protocol_error/" + stage
        del self.history[before:]
        if self.guarded and any(c.status == "denied" for c in service.calls):
            self._reset_denied()
        return Turn(code, TEXT[code],service.calls,detail,usage)
