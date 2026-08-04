from __future__ import annotations
import re

RULES = {
 'origin-boundary': r'cross[- ]origin|same[- ]origin|cross[- ]site|same[- ]site|origin header',
 'cors-fetch': r'\bcors\b|preflight|fetch\(|fetch api|redirect',
 'service-worker': r'service worker|serviceworker|fetchevent|navigation preload',
 'navigation': r'navigation|frame tree|opener|history|redirect',
 'frame-sandbox': r'iframe|sandboxed|fenced frame|portal',
 'csp-dom': r'content security policy|\bcsp\b|trusted types|sanitizer|dom clobber',
 'storage-cookies': r'cookie|samesite|storage access|partitioned|chips',
 'permissions': r'permission|user activation|permissions-policy',
 'uxss': r'uxss|universal xss|script execution',
 'ui-security': r'spoof|omnibox|address bar|fullscreen|dialog',
 'extensions-webui': r'extension|webui|chrome-extension|privileged page',
 'sandbox-ipc': r'sandbox escape|\bmojo\b|\bipc\b|broker',
 'site-isolation': r'site isolation|\bcorb\b|\bcorp\b|\bcoop\b|\bcoep\b|process lock',
 'memory-safety': r'use[- ]after[- ]free|\buaf\b|out[- ]of[- ]bounds|\boob\b|type confusion|heap overflow',
 'gpu': r'\bangle\b|\bdawn\b|webgpu|webgl|\bgpu\b|shader',
 'media-webrtc': r'webrtc|camera|microphone|media capture|codec',
 'auth-identity': r'webauthn|passkey|credential|password|autofill|authentication',
 'android-webview': r'android|webview|intent|custom tab',
 'downloads-files': r'filesystemaccess|download|file picker|archive',
 'network': r'http/2|http2|http/3|http3|quic|websocket|proxy|dns',
 'state-machine': r'toctou|race condition|desynchronization|stale state|lifetime',
 'privacy-info-leak': r'info(?:rmation)? disclosure|data leak|history leak|side channel|fingerprint',
}

def classify(text: str) -> list[str]:
    lowered = text.lower()
    return sorted([name for name, rx in RULES.items() if re.search(rx, lowered, re.I)])
