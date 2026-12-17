"""Local camera URL validation/credential encoding, without HTTPS gateway code."""
import ipaddress
from urllib.parse import quote,urlsplit,urlunsplit

def camera_url(value,username='',password=''):
    value=value.strip()
    if '://' not in value:value='http://'+value
    if any(c.isspace() for c in value):raise ValueError('Dia chi camera khong duoc chua khoang trang.')
    p=urlsplit(value)
    try:
        ip=ipaddress.IPv4Address(p.hostname)
        allowed=any(ip in ipaddress.ip_network(n) for n in ('10.0.0.0/8','172.16.0.0/12','192.168.0.0/16'))
        if not allowed or p.scheme not in ('http','https') or p.username is not None or p.query or p.fragment or (p.port is not None and not 1<=p.port<=65535):raise ValueError()
    except (ValueError,TypeError):raise ValueError('Nhập IP camera trong mạng kho, ví dụ http://192.168.1.24:8081/live.flv.')
    auth=quote(username,safe='')+':'+quote(password,safe='')+'@' if username else ''
    return urlunsplit((p.scheme,auth+p.netloc,p.path if p.path not in ('','/') else '/live.flv','',''))

