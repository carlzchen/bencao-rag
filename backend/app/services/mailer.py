# -*- coding: utf-8 -*-
"""
SMTP 邮件发送：新增药材入库后通知药库管理员。
版式按企业公文：抬头 → 标题与通知编号 → 称呼 → 事由 → 分节详情 → 结语署名 → 系统提示、免责声明与公司地址。
  v1 = 纯文本；v2 = HTML(图片以 CID 内嵌，收件端无需外链加载)。两者内容一致，HTML 不可用时显示纯文本。
未配置 TCM_SMTP_HOST/USER/PASSWORD 时进入 dry-run：只记录日志，不真正发信。
"""
from __future__ import annotations

import html
import logging
import mimetypes
import os
import smtplib
from datetime import datetime, timedelta, timezone
from email.header import Header
from email.mime.image import MIMEImage
from email.mime.multipart import MIMEMultipart
from email.mime.text import MIMEText
from email.utils import formataddr

import requests

from app.config import get_settings
from app.services.herb_names import clean_herb_name

logger = logging.getLogger(__name__)

UA = ("Mozilla/5.0 (Macintosh; Intel Mac OS X 10_15_7) AppleWebKit/537.36 "
      "(KHTML, like Gecko) Chrome/124.0 Safari/537.36")
MAX_IMAGES = 6
MAX_IMAGE_BYTES = 5 * 1024 * 1024
BEIJING = timezone(timedelta(hours=8))
FIELD_LABELS = (("alias", "别名"), ("taste", "性味"), ("function_text", "功能"), ("indication", "主治"))

NO_REPLY = "本邮件由系统自动发送，请勿直接回复。This is an automated message, please do not reply."
DISCLAIMER = (
    "本邮件及其附件仅供指定收件人使用，可能含有保密信息。如您并非指定收件人，请立即删除本邮件并告知发件人，"
    "严禁复制、转发、披露或以任何方式使用其内容。邮件所载药材性味、功能、主治及用法用量等信息整理自公开资料，"
    "仅供数据管理与学习参考，不构成任何医疗建议、诊断或处方依据，用药请遵医嘱。"
    "本公司不对因使用或依赖本邮件内容所造成的任何直接或间接损失承担责任；"
    "电子邮件在传输过程中可能被截取、篡改、延误或感染病毒，本公司对此亦不承担责任。"
)


class MailError(RuntimeError):
    pass


def _load_image(url: str) -> tuple[bytes, str] | None:
    """本地 /api/media 图片直接读盘(限制在 media 目录内)，远程图片带 Referer 下载。失败返回 None。"""
    s = get_settings()
    try:
        if url.startswith("/api/media/"):
            root = os.path.realpath(s.media_dir)
            path = os.path.realpath(os.path.join(root, url[len("/api/media/"):]))
            if not path.startswith(root + os.sep):
                return None
            with open(path, "rb") as f:
                data = f.read()
            ctype = mimetypes.guess_type(path)[0] or ""
        else:
            resp = requests.get(url, headers={"User-Agent": UA, "Referer": "https://www.daquan.com/"}, timeout=10)
            resp.raise_for_status()
            data = resp.content
            ctype = resp.headers.get("Content-Type") or mimetypes.guess_type(url)[0] or ""
        if not data or len(data) > MAX_IMAGE_BYTES or not ctype.startswith("image/"):
            return None
        return data, ctype.split("/", 1)[1].split(";")[0].strip()
    except Exception as exc:  # noqa: BLE001
        logger.info("[mailer] 图片加载失败，跳过: %s (%s)", url, exc)
        return None


def _context(herb_name: str, fields: dict, source_url: str | None, image_count: int,
             notification_id, herb_id) -> dict:
    s = get_settings()
    now = datetime.now(BEIJING)
    source = (fields.get("source") or "").strip()
    if source_url:
        method = "网页采集（HTML）"
    elif source.lower().endswith(".pdf"):
        method = "文档上传（PDF）"
    elif source.lower().endswith(".docx"):
        method = "文档上传（Word）"
    else:
        method = "系统入库"
    base = s.app_base_url.rstrip("/")
    return {
        "company": s.company_name, "company_en": s.company_name_en, "dept": s.company_dept,
        "address": s.company_address, "postcode": s.company_postcode, "phone": s.company_phone,
        "year": now.year,
        "name": clean_herb_name(herb_name) or herb_name,
        "notice_no": f"BCZK-{now:%Y%m%d}-{int(notification_id or 0):06d}",
        "time": f"{now:%Y年%m月%d日 %H:%M}",
        "summary": [
            ("药材名称", clean_herb_name(herb_name) or herb_name),
            ("药材编号", str(herb_id) if herb_id else "—"),
            ("入库方式", method),
            ("数据来源", source_url or source or "—"),
            ("入库状态", "已入库（Milvus 向量库与 MySQL 关系库双库一致）"),
        ],
        "details": [(label, str(fields[key])) for key, label in FIELD_LABELS if fields.get(key)],
        "image_count": image_count,
        "link": f"{base}/bencao?id={herb_id}" if herb_id and base else "",
    }


def _v1_text(ctx: dict) -> str:
    lines = [
        f"【{ctx['company']}】新增药材入库通知",
        f"通知编号：{ctx['notice_no']}    发送时间：{ctx['time']}（北京时间）",
        "",
        "尊敬的药库管理员，您好：",
        "",
        f"    本草智库药材知识库于 {ctx['time']}（北京时间）新增药材「{ctx['name']}」，"
        "系统已完成向量数据库（Milvus）与关系数据库（MySQL）的双库一致性写入。现将本次入库情况通知如下，请您知悉。",
        "",
        "一、入库概况",
    ]
    lines += [f"    {k}：{v}" for k, v in ctx["summary"]]
    lines += ["", "二、药材信息"]
    lines += [f"    {k}：{v}" for k, v in ctx["details"]] or ["    未识别到结构化字段，详见系统原文。"]
    lines += ["", "三、药材图片",
              f"    随信附图 {ctx['image_count']} 张。" if ctx["image_count"] else "    本次入库无图片。", ""]
    if ctx["link"]:
        lines += [f"如需查看完整资料，请访问：{ctx['link']}"]
    lines += ["如对本次入库内容有疑问，请及时联系数据运营中心核实处理。", "",
              "此致", "敬礼！", "", "Best regards,", ctx["company"], ctx["company_en"], ctx["dept"], "",
              "—" * 30, f"【系统邮件】{NO_REPLY}", "", f"免责声明：{DISCLAIMER}", "",
              f"公司地址：{ctx['address']}（邮编 {ctx['postcode']}）", f"服务热线：{ctx['phone']}",
              f"© {ctx['year']} {ctx['company']} 版权所有"]
    return "\n".join(lines)


def _v2_html(ctx: dict, cids: list[str]) -> str:
    e = html.escape
    font = "'PingFang SC','Hiragino Sans GB','Microsoft YaHei',Arial,sans-serif"
    kai = "'Kaiti SC','STKaiti','KaiTi',serif"

    def section(title: str) -> str:
        return (f'<div style="margin:24px 0 10px;padding-left:10px;border-left:3px solid #B3372E;'
                f'font-size:15px;font-weight:600;color:#2A2521">{title}</div>')

    def table(rows) -> str:
        cells = "".join(
            f'<tr><td style="width:92px;padding:9px 12px;background:#FAF6EE;border:1px solid #EFE6D3;'
            f'color:#6B6159;font-size:13px;vertical-align:top;white-space:nowrap">{e(k)}</td>'
            f'<td style="padding:9px 12px;border:1px solid #EFE6D3;font-size:13px;line-height:1.75;'
            f'color:#2A2521;word-break:break-all">{e(v)}</td></tr>'
            for k, v in rows
        )
        return f'<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="border-collapse:collapse">{cells}</table>'

    details = table(ctx["details"]) if ctx["details"] else \
        '<p style="margin:0;font-size:13px;color:#8C8176">未识别到结构化字段，详见系统原文。</p>'
    images = "".join(
        f'<img src="cid:{cid}" width="176" height="176" alt="{e(ctx["name"])}" '
        f'style="width:176px;height:176px;object-fit:cover;margin:0 8px 8px 0;border:1px solid #EFE6D3" />'
        for cid in cids
    ) or '<p style="margin:0;font-size:13px;color:#8C8176">本次入库无图片。</p>'
    button = (
        f'<table role="presentation" cellpadding="0" cellspacing="0" style="margin:22px 0 4px"><tr>'
        f'<td style="background:#B3372E;border-radius:3px"><a href="{e(ctx["link"])}" '
        f'style="display:inline-block;padding:10px 26px;font-size:14px;color:#FFFFFF;text-decoration:none;'
        f'letter-spacing:1px">查看药材详情</a></td></tr></table>'
    ) if ctx["link"] else ""

    return f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"></head>
<body style="margin:0;padding:0;background:#F2ECDF">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#F2ECDF"><tr><td align="center" style="padding:28px 12px">
<table role="presentation" width="640" cellpadding="0" cellspacing="0"
       style="width:640px;max-width:100%;background:#FFFFFF;border:1px solid #E2D6BE;font-family:{font};color:#2A2521">
  <tr><td style="background:#8D2821;height:4px;font-size:0;line-height:0">&nbsp;</td></tr>
  <tr><td style="padding:20px 32px 16px;border-bottom:1px solid #EFE6D3">
    <table role="presentation" width="100%" cellpadding="0" cellspacing="0"><tr>
      <td width="46" valign="middle"><div style="width:44px;height:44px;line-height:44px;text-align:center;background:#B3372E;
          color:#FBF3E6;font-size:22px;font-family:{kai};border-radius:4px">草</div></td>
      <td valign="middle" style="padding-left:12px">
        <div style="font-size:16px;font-weight:600;letter-spacing:1px;color:#2A2521">{e(ctx["company"])}</div>
        <div style="font-size:11px;color:#8C8176">{e(ctx["company_en"])}</div></td>
      <td align="right" valign="middle" style="font-size:12px;color:#8C8176;white-space:nowrap">药材数据管理通知</td>
    </tr></table></td></tr>

  <tr><td style="padding:26px 32px 0">
    <div style="font-size:20px;font-weight:600;color:#2A2521">新增药材入库通知</div>
    <div style="margin-top:6px;font-size:12px;color:#8C8176">通知编号：{e(ctx["notice_no"])}　｜　发送时间：{e(ctx["time"])}（北京时间）</div>
  </td></tr>

  <tr><td style="padding:20px 32px 8px;font-size:14px;line-height:1.9;color:#2A2521">
    <p style="margin:0 0 10px">尊敬的药库管理员，您好：</p>
    <p style="margin:0;text-indent:2em">本草智库药材知识库于 {e(ctx["time"])}（北京时间）新增药材「<b style="color:#8D2821">{e(ctx["name"])}</b>」，系统已完成向量数据库（Milvus）与关系数据库（MySQL）的双库一致性写入。现将本次入库情况通知如下，请您知悉。</p>
    {section("一、入库概况")}{table(ctx["summary"])}
    {section("二、药材信息")}{details}
    {section("三、药材图片")}<div>{images}</div>
    {button}
    <p style="margin:18px 0 0;text-indent:2em">如对本次入库内容有疑问，请及时联系数据运营中心核实处理。</p>
    <p style="margin:22px 0 0">此致<br>敬礼！</p>
    <p style="margin:18px 0 0;line-height:1.7">Best regards,<br>
      <b>{e(ctx["company"])}</b><br>
      <span style="font-size:12px;color:#6B6159">{e(ctx["company_en"])}</span><br>
      <span style="font-size:13px;color:#6B6159">{e(ctx["dept"])}</span></p>
  </td></tr>

  <tr><td style="padding:22px 32px 26px;background:#FAF6EE;border-top:1px solid #EFE6D3;font-size:12px;line-height:1.8;color:#8C8176">
    <p style="margin:0 0 8px;color:#6B6159"><b>【系统邮件】</b>{e(NO_REPLY)}</p>
    <p style="margin:0 0 10px"><b style="color:#6B6159">免责声明：</b>{e(DISCLAIMER)}</p>
    <p style="margin:0">公司地址：{e(ctx["address"])}（邮编 {e(ctx["postcode"])}）<br>
      服务热线：{e(ctx["phone"])}<br>© {ctx["year"]} {e(ctx["company"])} 版权所有</p>
  </td></tr>
</table>
</td></tr></table>
</body></html>"""


def build_message(*, subject: str, herb_name: str, images: list[str], template: str = "v2",
                  fields: dict | None = None, source_url: str | None = None,
                  notification_id=None, herb_id=None) -> tuple[MIMEMultipart, int]:
    """组装 MIME 邮件(不含收件人头)，返回 (邮件, 实际内嵌图片数)。单独拆出便于预览与测试。"""
    fields = fields or {}
    loaded = [img for img in (_load_image(u) for u in (images or [])[:MAX_IMAGES]) if img]
    ctx = _context(herb_name, fields, source_url, len(loaded), notification_id, herb_id)
    msg = MIMEMultipart("related")
    msg["Subject"] = Header(subject, "utf-8")
    alt = MIMEMultipart("alternative")
    alt.attach(MIMEText(_v1_text(ctx), "plain", "utf-8"))
    cids = [f"herb{i}@bencao" for i in range(len(loaded))]
    if template == "v2":
        alt.attach(MIMEText(_v2_html(ctx, cids), "html", "utf-8"))
    msg.attach(alt)
    for cid, (data, subtype) in zip(cids, loaded):
        part = MIMEImage(data, _subtype=subtype)
        part.add_header("Content-ID", f"<{cid}>")
        part.add_header("Content-Disposition", "inline" if template == "v2" else "attachment",
                        filename=f"{cid.split('@')[0]}.{subtype}")
        msg.attach(part)
    return msg, len(loaded)


def send_mail(
    *, to_addr: str, cc_addr: str, bcc_addr: str, subject: str, herb_name: str,
    images: list[str], template: str = "v2", fields: dict | None = None, source_url: str | None = None,
    notification_id=None, herb_id=None,
) -> None:
    s = get_settings()

    def split(v):
        return [a.strip() for a in (v or "").split(",") if a.strip()]

    to_list, cc_list, bcc_list = split(to_addr), split(cc_addr), split(bcc_addr)
    if not to_list:
        raise MailError("没有主送收件人")
    if not (s.smtp_host and s.smtp_user and s.smtp_password):
        logger.warning("[mailer] 未配置 TCM_SMTP_*，dry-run 跳过真实发信: to=%s subject=%s", to_list, subject)
        return

    msg, _ = build_message(subject=subject, herb_name=herb_name, images=images, template=template,
                           fields=fields, source_url=source_url, notification_id=notification_id, herb_id=herb_id)
    msg["From"] = formataddr((s.company_name or s.smtp_from or s.smtp_user, s.smtp_user), charset="utf-8")
    msg["To"] = ", ".join(to_list)
    if cc_list:
        msg["Cc"] = ", ".join(cc_list)
    try:
        with smtplib.SMTP_SSL(s.smtp_host, s.smtp_port, timeout=30) as server:
            server.login(s.smtp_user, s.smtp_password)
            server.sendmail(s.smtp_user, to_list + cc_list + bcc_list, msg.as_string())
    except smtplib.SMTPAuthenticationError as exc:
        raise MailError(
            f"SMTP 认证失败({exc.smtp_code})：请在邮箱设置中开启 SMTP 服务，"
            f"并把 TCM_SMTP_PASSWORD 换成「客户端授权码」"
        ) from exc
    except Exception as exc:  # noqa: BLE001
        raise MailError(f"SMTP 发送失败: {exc}") from exc


# ======================================================================
# 鹰眼告警邮件：与入库通知同一套企业公文外观，用等级配色区分严重/致命
# ======================================================================
LEVEL_STYLE = {
    "fatal": {"cn": "致命", "bar": "#8D2821", "tag": "#B3372E", "note": "本告警等级为「致命」，已抄送接口人领导进行升级处理。"},
    "severe": {"cn": "严重", "bar": "#A06A34", "tag": "#A06A34", "note": "本告警等级为「严重」，已通知接口人跟进处理。"},
}
ADVICE = {
    "app": "请按「根源定位」中的文件与行号排查代码；若为依赖异常，请先确认对应容器状态与网络连通性。",
    "prometheus": "该告警由 Prometheus 指标规则触发，请打开 Grafana 鹰眼看板查看指标曲线，定位异常时间段。",
}


def _alert_html(ctx: dict) -> str:
    e = html.escape
    font = "'PingFang SC','Hiragino Sans GB','Microsoft YaHei',Arial,sans-serif"
    mono = "'SFMono-Regular',Consolas,'Liberation Mono',Menlo,monospace"
    style = LEVEL_STYLE.get(ctx["level"], LEVEL_STYLE["severe"])

    def section(title):
        return (f'<div style="margin:22px 0 10px;padding-left:10px;border-left:3px solid {style["tag"]};'
                f'font-size:15px;font-weight:600;color:#2A2521">{title}</div>')

    def table(rows):
        cells = "".join(
            f'<tr><td style="width:96px;padding:9px 12px;background:#FAF6EE;border:1px solid #EFE6D3;'
            f'color:#6B6159;font-size:13px;white-space:nowrap;vertical-align:top">{e(k)}</td>'
            f'<td style="padding:9px 12px;border:1px solid #EFE6D3;font-size:13px;line-height:1.7;'
            f'color:#2A2521;word-break:break-all">{v}</td></tr>' for k, v in rows)
        return f'<table role="presentation" width="100%" style="border-collapse:collapse">{cells}</table>'

    def pre(text):
        return (f'<pre style="margin:0;padding:12px 14px;background:#2A2521;color:#E8E0D2;font-family:{mono};'
                f'font-size:12px;line-height:1.7;white-space:pre-wrap;word-break:break-all;'
                f'border-radius:3px;overflow-x:auto">{e(text)}</pre>')

    root_rows = [
        ("文件", f'<span style="font-family:{mono};font-size:12px">{e(ctx["file"] or "—")}</span>'),
        ("方法", f'<span style="font-family:{mono};font-size:12px">{e(ctx["method"] or "—")}()</span>'),
        ("行号", f'<b style="color:{style["tag"]}">第 {e(str(ctx["line"] or "—"))} 行</b>'),
    ]
    if ctx.get("code"):
        root_rows.append(("代码", f'<span style="font-family:{mono};font-size:12px">{e(ctx["code"])}</span>'))
    if ctx.get("root_hint"):
        root_rows.append(("根源判断", e(ctx["root_hint"])))

    return f"""<!DOCTYPE html>
<html lang="zh-CN"><head><meta charset="utf-8"><meta name="viewport" content="width=device-width,initial-scale=1"></head>
<body style="margin:0;padding:0;background:#F2ECDF">
<table role="presentation" width="100%" cellpadding="0" cellspacing="0" style="background:#F2ECDF"><tr><td align="center" style="padding:28px 12px">
<table role="presentation" width="680" cellpadding="0" cellspacing="0"
       style="width:680px;max-width:100%;background:#FFFFFF;border:1px solid #E2D6BE;font-family:{font};color:#2A2521">
  <tr><td style="background:{style["bar"]};height:5px;font-size:0;line-height:0">&nbsp;</td></tr>
  <tr><td style="padding:20px 32px 16px;border-bottom:1px solid #EFE6D3">
    <table role="presentation" width="100%"><tr>
      <td width="46" valign="middle"><div style="width:44px;height:44px;line-height:44px;text-align:center;
          background:{style["tag"]};color:#FBF3E6;font-size:20px;border-radius:4px">鹰</div></td>
      <td valign="middle" style="padding-left:12px">
        <div style="font-size:16px;font-weight:600;letter-spacing:1px">鹰眼监控 · {e(ctx["project"])}</div>
        <div style="font-size:11px;color:#8C8176">Eagle Eye Monitoring · Prometheus + Grafana</div></td>
      <td align="right" valign="middle">
        <span style="display:inline-block;padding:4px 12px;background:{style["tag"]};color:#FFFFFF;
              font-size:13px;font-weight:600;border-radius:3px">{style["cn"]}告警</span></td>
    </tr></table></td></tr>

  <tr><td style="padding:24px 32px 0">
    <div style="font-size:19px;font-weight:600">{e(ctx["title"])}</div>
    <div style="margin-top:6px;font-size:12px;color:#8C8176">告警编号：EAGLE-{e(ctx["alert_no"])}　｜　发生时间：{e(ctx["time"])}（北京时间）</div>
  </td></tr>

  <tr><td style="padding:16px 32px 8px;font-size:14px;line-height:1.9">
    <p style="margin:0 0 6px">{e(ctx["greeting"])}</p>
    <p style="margin:0;text-indent:2em">鹰眼监控系统于 {e(ctx["time"])} 检测到 <b>{e(ctx["project"])}</b> 发生
      <b style="color:{style["tag"]}">{style["cn"]}</b>级异常，现将异常详情与定位结果通报如下，请及时处理。</p>

    {section("一、异常概要")}
    {table([
        ("项目名称", e(ctx["project"])),
        ("发生时间", e(ctx["time"])),
        ("异常等级", f'<b style="color:{style["tag"]}">{style["cn"]}</b>'),
        ("告警来源", "应用运行时异常（含代码堆栈）" if ctx["source"] == "app" else "Prometheus 指标规则"),
        ("受影响接口", e(ctx.get("request_path") or "—")),
        ("累计次数", e(str(ctx.get("occurrences", 1)))),
    ])}

    {section("二、原始异常")}
    {pre(f'{ctx["exception_type"]}: {ctx["message"]}')}

    {section("三、异常根源定位")}
    {table(root_rows)}

    {section("四、调用堆栈") + pre(ctx["stack"]) if ctx.get("stack") else ""}

    {section("五、处置建议")}
    <p style="margin:0 0 8px">{e(ctx["advice"])}</p>
    <p style="margin:0;color:#8C8176;font-size:13px">{e(style["note"])}</p>

    <table role="presentation" cellpadding="0" cellspacing="0" style="margin:22px 0 4px"><tr>
      <td style="background:{style["tag"]};border-radius:3px"><a href="{e(ctx["eagle_url"])}"
        style="display:inline-block;padding:10px 24px;font-size:14px;color:#FFFFFF;text-decoration:none">打开鹰眼页面</a></td>
      <td style="padding-left:12px"><a href="{e(ctx["grafana_url"])}"
        style="font-size:13px;color:#34495C">查看 Grafana 监控看板 →</a></td>
    </tr></table>

    <p style="margin:22px 0 0">此致<br>敬礼！</p>
    <p style="margin:18px 0 0;line-height:1.7">Best regards,<br>
      <b>{e(ctx["company"])}</b><br>
      <span style="font-size:13px;color:#6B6159">鹰眼监控系统（自动告警）</span></p>
  </td></tr>

  <tr><td style="padding:20px 32px 24px;background:#FAF6EE;border-top:1px solid #EFE6D3;font-size:12px;line-height:1.8;color:#8C8176">
    <p style="margin:0 0 8px;color:#6B6159"><b>【系统邮件】</b>{e(NO_REPLY)}</p>
    <p style="margin:0 0 10px"><b style="color:#6B6159">免责声明：</b>{e(DISCLAIMER)}</p>
    <p style="margin:0">公司地址：{e(ctx["address"])}（邮编 {e(ctx["postcode"])}）<br>
      服务热线：{e(ctx["phone"])}<br>© {ctx["year"]} {e(ctx["company"])} 版权所有</p>
  </td></tr>
</table></td></tr></table></body></html>"""


def _alert_text(ctx: dict) -> str:
    style = LEVEL_STYLE.get(ctx["level"], LEVEL_STYLE["severe"])
    lines = [
        f"【鹰眼监控 · {style['cn']}告警】{ctx['project']}",
        f"告警编号：EAGLE-{ctx['alert_no']}    发生时间：{ctx['time']}（北京时间）", "",
        ctx["greeting"], "",
        f"    鹰眼监控系统于 {ctx['time']} 检测到 {ctx['project']} 发生{style['cn']}级异常，详情如下。", "",
        "一、异常概要",
        f"    项目名称：{ctx['project']}",
        f"    发生时间：{ctx['time']}",
        f"    异常等级：{style['cn']}",
        f"    告警来源：{'应用运行时异常' if ctx['source'] == 'app' else 'Prometheus 指标规则'}",
        f"    受影响接口：{ctx.get('request_path') or '—'}",
        f"    累计次数：{ctx.get('occurrences', 1)}", "",
        "二、原始异常",
        f"    {ctx['exception_type']}: {ctx['message']}", "",
        "三、异常根源定位",
        f"    文件：{ctx['file'] or '—'}",
        f"    方法：{ctx['method'] or '—'}()",
        f"    行号：第 {ctx['line'] or '—'} 行",
    ]
    if ctx.get("code"):
        lines.append(f"    代码：{ctx['code']}")
    if ctx.get("root_hint"):
        lines.append(f"    根源判断：{ctx['root_hint']}")
    if ctx.get("stack"):
        lines += ["", "四、调用堆栈", ctx["stack"]]
    lines += ["", "五、处置建议", f"    {ctx['advice']}", f"    {style['note']}", "",
              f"鹰眼页面：{ctx['eagle_url']}", f"监控看板：{ctx['grafana_url']}", "",
              "此致", "敬礼！", "", "Best regards,", ctx["company"], "鹰眼监控系统（自动告警）", "",
              "—" * 30, f"【系统邮件】{NO_REPLY}", "", f"免责声明：{DISCLAIMER}", "",
              f"公司地址：{ctx['address']}（邮编 {ctx['postcode']}）", f"服务热线：{ctx['phone']}"]
    return "\n".join(lines)


def send_alert_mail(payload: dict) -> None:
    """发送鹰眼告警邮件。payload 由 services/alerting.py 组装。"""
    s = get_settings()
    level = payload.get("level", "severe")
    occurred = payload.get("occurred_at")
    try:
        when = datetime.fromisoformat(occurred).replace(tzinfo=timezone.utc).astimezone(BEIJING)
    except Exception:  # noqa: BLE001
        when = datetime.now(BEIJING)
    owner = s.owner_name or "接口人"
    ctx = {
        "project": payload.get("project") or s.project_name,
        "level": level,
        "title": payload.get("title", ""),
        "source": payload.get("source", "app"),
        "exception_type": payload.get("exception_type", "Exception"),
        "message": payload.get("message", ""),
        "file": payload.get("file", ""), "method": payload.get("method", ""),
        "line": payload.get("line", 0), "code": payload.get("code", ""),
        "stack": payload.get("stack", ""), "root_hint": payload.get("root_hint", ""),
        "request_path": payload.get("request_path", ""), "occurrences": payload.get("occurrences", 1),
        "alert_no": f"{when:%Y%m%d}-{int(payload.get('alert_id') or 0):05d}",
        "time": f"{when:%Y-%m-%d %H:%M:%S}",
        "greeting": f"{owner}，您好：",
        "advice": ADVICE.get(payload.get("source", "app"), ADVICE["app"]),
        "eagle_url": f"{s.app_base_url.rstrip('/')}/eagle",
        "grafana_url": s.grafana_url,
        "company": s.company_name, "address": s.company_address,
        "postcode": s.company_postcode, "phone": s.company_phone, "year": when.year,
    }

    to_list = [a.strip() for a in (payload.get("to_addr") or "").split(",") if a.strip()]
    cc_list = [a.strip() for a in (payload.get("cc_addr") or "").split(",") if a.strip()]
    if not to_list:
        raise MailError("告警邮件没有主送收件人(请配置 TCM_OWNER_EMAIL)")
    if not (s.smtp_host and s.smtp_user and s.smtp_password):
        logger.warning("[mailer] 未配置 SMTP，dry-run 跳过告警邮件: %s", payload.get("subject"))
        return

    msg = MIMEMultipart("alternative")
    msg["Subject"] = Header(payload.get("subject") or ctx["title"], "utf-8")
    msg["From"] = formataddr((f"鹰眼监控 · {s.company_name}", s.smtp_user), charset="utf-8")
    msg["To"] = ", ".join(to_list)
    if cc_list:
        msg["Cc"] = ", ".join(cc_list)
    msg["X-Priority"] = "1" if level == "fatal" else "3"
    msg.attach(MIMEText(_alert_text(ctx), "plain", "utf-8"))
    msg.attach(MIMEText(_alert_html(ctx), "html", "utf-8"))

    try:
        with smtplib.SMTP_SSL(s.smtp_host, s.smtp_port, timeout=30) as server:
            server.login(s.smtp_user, s.smtp_password)
            server.sendmail(s.smtp_user, to_list + cc_list, msg.as_string())
        logger.info("[mailer] 告警邮件已发送 level=%s to=%s cc=%s", level, to_list, cc_list)
    except Exception as exc:  # noqa: BLE001
        raise MailError(f"告警邮件发送失败: {exc}") from exc
