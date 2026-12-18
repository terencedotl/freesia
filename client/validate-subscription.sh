#!/usr/bin/env bash

set -euo pipefail

PROFILE_PATH="${1:-client/local-config/clash-verge-check.yaml}"

[[ -f "${PROFILE_PATH}" ]] || {
    echo "Profile not found: ${PROFILE_PATH}" >&2
    exit 1
}

required_patterns=(
    '^mode: rule$'
    '^mixed-port: '
    '^proxies:'
    '^proxy-groups:'
    '^rules:'
    'type: vless'
    'packet-encoding: xudp'
    'reality-opts:'
    'support-x25519mlkem768: true'
    "name: [\"']?Auto[\"']?$"
    'IP-CIDR,.*?/32,DIRECT,no-resolve'
    'DOMAIN-SUFFIX,github.com,PROXY'
    'DOMAIN-SUFFIX,githubusercontent.com,PROXY'
    'DOMAIN-SUFFIX,githubcopilot.com,PROXY'
    'DOMAIN-SUFFIX,outlook.com,DIRECT'
    'DOMAIN-SUFFIX,office365.com,DIRECT'
    'DOMAIN-SUFFIX,office.net,DIRECT'
    'DOMAIN-SUFFIX,apple.com,DIRECT'
    'DOMAIN-SUFFIX,apple.com.cn,DIRECT'
    'DOMAIN-SUFFIX,itunes.com,DIRECT'
    'DOMAIN-SUFFIX,icloud.com,DIRECT'
    'DOMAIN-SUFFIX,icloud.com.cn,DIRECT'
    'DOMAIN-SUFFIX,apple-cloudkit.com,DIRECT'
    'DOMAIN-SUFFIX,apps.apple.com,DIRECT'
    'DOMAIN-SUFFIX,appstore.com,DIRECT'
    'DOMAIN-SUFFIX,itunes.apple.com,DIRECT'
    'DOMAIN-SUFFIX,mail.me.com,DIRECT'
    'DOMAIN-SUFFIX,mail.icloud.com.cn,DIRECT'
    'DOMAIN-SUFFIX,mzstatic.com,DIRECT'
    'DOMAIN-SUFFIX,cdn-apple.com,DIRECT'
    'DOMAIN-SUFFIX,swcdn.apple.com,DIRECT'
    'DOMAIN-SUFFIX,appldnld.apple.com,DIRECT'
    'DOMAIN-SUFFIX,devstreaming-cdn.apple.com,DIRECT'
    'DOMAIN-SUFFIX,10086.cn,DIRECT'
    'DOMAIN-SUFFIX,cmpassport.com,DIRECT'
    'DOMAIN-SUFFIX,10010.com,DIRECT'
    'DOMAIN-SUFFIX,wosms.cn,DIRECT'
    'DOMAIN-SUFFIX,189.cn,DIRECT'
    'DOMAIN-SUFFIX,id6.me,DIRECT'
    'DOMAIN-SUFFIX,10099.com.cn,DIRECT'
    'DOMAIN-SUFFIX,taobao.com,DIRECT'
    'DOMAIN-SUFFIX,tmall.com,DIRECT'
    'DOMAIN-SUFFIX,alicdn.com,DIRECT'
    'DOMAIN-SUFFIX,alipay.com,DIRECT'
    'DOMAIN-SUFFIX,cainiao.com,DIRECT'
    'DOMAIN-SUFFIX,doubao.com,DIRECT'
    'DOMAIN-SUFFIX,byteimg.com,DIRECT'
    'DOMAIN-SUFFIX,weixin.qq.com,DIRECT'
    'DOMAIN-SUFFIX,bilibili.com,DIRECT'
    'DOMAIN-SUFFIX,xiaohongshu.com,DIRECT'
    'DOMAIN-SUFFIX,douyin.com,DIRECT'
    'DOMAIN-SUFFIX,douyinvod.com,DIRECT'
    'DOMAIN-SUFFIX,snssdk.com,DIRECT'
    'DOMAIN-SUFFIX,amemv.com,DIRECT'
    'DOMAIN-SUFFIX,lf3-static.bytednsdoc.com,DIRECT'
    'DOMAIN-SUFFIX,v5-dy-o-abtest.zjcdn.com,DIRECT'
    'DOMAIN-SUFFIX,ixiguavideo.com,DIRECT'
    'DOMAIN-SUFFIX,weibo.com,DIRECT'
    'DOMAIN-SUFFIX,zhihu.com,DIRECT'
    'DOMAIN-SUFFIX,douban.com,DIRECT'
    'DOMAIN-SUFFIX,dianping.com,DIRECT'
    'DOMAIN-SUFFIX,dpfile.com,DIRECT'
    'DOMAIN-SUFFIX,meituan.com,DIRECT'
    'DOMAIN-SUFFIX,amap.com,DIRECT'
    'DOMAIN-SUFFIX,autonavi.com,DIRECT'
    'DOMAIN-SUFFIX,oray.com,DIRECT'
    'DOMAIN-SUFFIX,oray.net,DIRECT'
    'DOMAIN-SUFFIX,uuyc.163.com,DIRECT'
    'DOMAIN-SUFFIX,netease.com,DIRECT'
    'DOMAIN-SUFFIX,todesk.com,DIRECT'
    'DOMAIN-SUFFIX,lkcoffee.com,DIRECT'
    'DOMAIN-SUFFIX,luckincoffeecdn.com,DIRECT'
    'DOMAIN-SUFFIX,npmjs.com,DIRECT'
    'DOMAIN-SUFFIX,npmjs.org,DIRECT'
    'DOMAIN-SUFFIX,captcha-delivery.com,DIRECT'
    'DOMAIN-SUFFIX,mihoyo.com,DIRECT'
    'DOMAIN-SUFFIX,yuanshen.com,DIRECT'
    'DOMAIN-SUFFIX,ninebot.com,DIRECT'
    'DOMAIN-SUFFIX,niu.com,DIRECT'
    'DOMAIN-SUFFIX,byd.com,DIRECT'
    'DOMAIN-SUFFIX,huaweicloud.com,DIRECT'
    'DOMAIN-SUFFIX,myhuaweicloud.com,DIRECT'
    'DOMAIN-SUFFIX,cloud.tencent.com,DIRECT'
    'DOMAIN-SUFFIX,tencentcloudapi.com,DIRECT'
    'GEOSITE,cn,DIRECT'
    'GEOIP,CN,DIRECT,no-resolve'
    'DOMAIN-SUFFIX,openai.com,PROXY'
    'DOMAIN-SUFFIX,gemini.google.com,PROXY'
    'DOMAIN-SUFFIX,google.com,PROXY'
    'DOMAIN-SUFFIX,googleapis.com,PROXY'
    'DOMAIN-SUFFIX,clients6.google.com,PROXY'
    'DOMAIN-SUFFIX,gstatic.com,PROXY'
    'DOMAIN-SUFFIX,googleusercontent.com,PROXY'
    'DOMAIN-SUFFIX,deepmind.com,PROXY'
    'DOMAIN-SUFFIX,deepmind.google,PROXY'
    'DOMAIN-SUFFIX,ai.google.dev,PROXY'
    'DOMAIN-SUFFIX,microsoft.com,DIRECT'
    'MATCH,PROXY'
)

if grep -Eq "^[[:space:]]+server: '[^']*:[^']*'$" "${PROFILE_PATH}"; then
    required_patterns+=(
        'IP-CIDR6,.*?/128,DIRECT,no-resolve'
    )
fi

for pattern in "${required_patterns[@]}"; do
    if ! grep -Eq "${pattern}" "${PROFILE_PATH}"; then
        echo "Missing required content: ${pattern}" >&2
        exit 1
    fi
done

if ! awk '
    /^[ \t]*-[ \t]+DOMAIN-SUFFIX,gemini\.google\.com,PROXY[ \t]*$/ { gemini = NR }
    /^[ \t]*-[ \t]+DOMAIN-SUFFIX,google\.com,PROXY[ \t]*$/ { google = NR }
    /^[ \t]*-[ \t]+DOMAIN-SUFFIX,googleapis\.com,PROXY[ \t]*$/ { googleapis = NR }
    /^[ \t]*-[ \t]+DOMAIN-SUFFIX,clients6\.google\.com,PROXY[ \t]*$/ { clients6 = NR }
    /^[ \t]*-[ \t]+DOMAIN-SUFFIX,gstatic\.com,PROXY[ \t]*$/ { gstatic = NR }
    /^[ \t]*-[ \t]+DOMAIN-SUFFIX,googleusercontent\.com,PROXY[ \t]*$/ { googleusercontent = NR }
    /^[ \t]*-[ \t]+DOMAIN-SUFFIX,deepmind\.com,PROXY[ \t]*$/ { deepmind_com = NR }
    /^[ \t]*-[ \t]+DOMAIN-SUFFIX,deepmind\.google,PROXY[ \t]*$/ { deepmind_google = NR }
    /^[ \t]*-[ \t]+DOMAIN-SUFFIX,ai\.google\.dev,PROXY[ \t]*$/ { ai_google_dev = NR }
    /^[ \t]*-[ \t]+GEOSITE,cn,DIRECT[ \t]*$/ { domestic = NR }
    /^[ \t]*-[ \t]+GEOIP,CN,DIRECT,no-resolve[ \t]*$/ { china_ip = NR }
    /^[ \t]*-[ \t]+MATCH,PROXY[ \t]*$/ { fallback = NR }
    END {
        exit !(gemini && google && googleapis && clients6 && gstatic &&
            googleusercontent && deepmind_com && deepmind_google && ai_google_dev &&
            domestic && china_ip && fallback &&
            gemini < domestic && google < domestic && googleapis < domestic &&
            clients6 < domestic && gstatic < domestic && googleusercontent < domestic &&
            deepmind_com < domestic && deepmind_google < domestic && ai_google_dev < domestic &&
            domestic < china_ip && china_ip < fallback)
    }
' "${PROFILE_PATH}"; then
    echo "Gemini/Google proxy rules must appear before GEOSITE,cn,DIRECT in ${PROFILE_PATH}" >&2
    exit 1
fi

python3 - "${PROFILE_PATH}" <<'PY'
import sys

path = sys.argv[1]

try:
    import yaml
except Exception:
    print("PyYAML is not available; skipped structural YAML validation.")
    sys.exit(0)

try:
    with open(path, "r", encoding="utf-8") as handle:
        profile = yaml.safe_load(handle)
except Exception as exc:
    print(f"Invalid YAML: {exc}", file=sys.stderr)
    sys.exit(1)

if not isinstance(profile, dict):
    print("Profile must be a YAML mapping.", file=sys.stderr)
    sys.exit(1)

checks = (
    ("proxies", list),
    ("proxy-groups", list),
    ("rules", list),
)

for key, expected_type in checks:
    value = profile.get(key)
    if not isinstance(value, expected_type) or not value:
        print(f"Profile must contain a non-empty {key} list.", file=sys.stderr)
        sys.exit(1)

proxy = profile["proxies"][0]
if not isinstance(proxy, dict):
    print("The first proxy entry must be a mapping.", file=sys.stderr)
    sys.exit(1)

required_proxy_keys = (
    "name",
    "type",
    "server",
    "port",
    "uuid",
    "network",
    "tls",
    "flow",
    "servername",
    "client-fingerprint",
    "packet-encoding",
    "reality-opts",
)

missing = [key for key in required_proxy_keys if key not in proxy]
if missing:
    print(f"Proxy is missing required keys: {', '.join(missing)}", file=sys.stderr)
    sys.exit(1)

if proxy.get("type") != "vless":
    print("The first proxy must be type vless.", file=sys.stderr)
    sys.exit(1)

if not isinstance(proxy.get("reality-opts"), dict):
    print("Proxy reality-opts must be a mapping.", file=sys.stderr)
    sys.exit(1)

for key in ("public-key", "short-id"):
    if key not in proxy["reality-opts"]:
        print(f"Proxy reality-opts is missing {key}.", file=sys.stderr)
        sys.exit(1)
PY

echo "Validated profile: ${PROFILE_PATH}"
