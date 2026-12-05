# Allowing WebAssembly on one page, not the whole site

_2026-12-05. Runbook: [website §5](../runbooks/website.md#webassembly-on-the-tensor-lib-page-projectstensor-lib)._

## Problem

The tensor-lib project page has a "Try it" demo: the C++ library, compiled
to WebAssembly, runs in the visitor's browser and fills two grids of numbers
and their sum. On the live site the grids stayed empty.

The site's Content Security Policy is `default-src 'self'; …`. With no
`script-src` of its own, scripts fall back to `default-src 'self'`, and that
does not allow compiling WebAssembly. The browser blocks it.

## Options

| Option | Effect |
|---|---|
| `'unsafe-eval'` | Allows WebAssembly **and** `eval()` / `new Function()`: too broad |
| `'wasm-unsafe-eval'` on the whole site | Works, but gives every page a right only one page needs |
| **`'wasm-unsafe-eval'` on `/projects/tensor-lib/` only** | Chosen: the demo works, every other page is unchanged |

`'wasm-unsafe-eval'` only allows compiling WebAssembly; the `.wasm` file still
has to come from `'self'`. `eval()` and outside scripts stay blocked. The
demo's loader is built without `eval` (`-sDYNAMIC_EXECUTION=0`), so nothing
more is needed.

## Change

In `ansible/templates/nginx-website.conf.j2`, a new CSP and an nginx
`location` that uses it. nginx drops the server's `add_header` lines in a
location that has its own, so the location sets all five security headers
again through the existing macro:

```jinja
{% set wasm_csp = site_csp ~ "; script-src 'self' 'wasm-unsafe-eval'" %}
...
    location /projects/tensor-lib/ {
        try_files $uri $uri/ =404;
{{ security_headers(wasm_csp, "        ") }}    }
```

## Applying it

The dry run (`ansible-playbook website.yml --check --diff -K`) showed only the
new block in the nginx config. The real run:

```console
TASK [Site configuration] ******************************************************
@@ -45,6 +45,19 @@
     location = /projects/ {
         return 302 /#projects;
+    }
+
+    location /projects/tensor-lib/ {
+        try_files $uri $uri/ =404;
...
changed: [raspberrypi]

RUNNING HANDLER [Check nginx configuration] ************************************
ok: [raspberrypi]

RUNNING HANDLER [Reload nginx service] *****************************************
changed: [raspberrypi]
...
PLAY RECAP *********************************************************************
raspberrypi                : ok=54   changed=2    unreachable=0    failed=0    skipped=0
```

A second run from the committed `main` changed nothing (`changed=0`): the
live config is the one in the repo.

## Result

✅ The demo page has the new CSP and keeps the other four headers:

```console
$ curl -sI https://polcarboni.dev/projects/tensor-lib/ | grep -iE 'content-security|permissions-policy|strict-transport|x-content-type|referrer-policy'
content-security-policy: default-src 'self'; img-src 'self' https://i.ytimg.com https://covers.openlibrary.org https://archive.org https://*.us.archive.org; object-src 'none'; base-uri 'self'; form-action 'none'; frame-ancestors 'none'; script-src 'self' 'wasm-unsafe-eval'
permissions-policy: camera=(), microphone=(), geolocation=(), payment=(), usb=()
referrer-policy: strict-origin-when-cross-origin
strict-transport-security: max-age=31536000
x-content-type-options: nosniff
```

✅ The `.wasm` file has the right type (needed for the fast streaming load):

```console
$ curl -sI https://polcarboni.dev/projects/tensor-lib/demo/1fcdf01-749830/tensor-lib.wasm | grep -i content-type
content-type: application/wasm
x-content-type-options: nosniff
```

❌ The home page does not get the extra right (no output):

```console
$ curl -sI https://polcarboni.dev/ | grep -i wasm-unsafe-eval
$
```

✅ In the browser (Firefox, Ctrl+F5) the demo fills the grids, and the sum
matches the program output in the page's terminal window
(`2.04 4.46 5.15 / 6.20 7.95 -5.69 / -10.90 6.32 1.64`).

❌ `eval` is still refused on the demo page (Firefox console):

```console
>> eval('1+1')
Content-Security-Policy: The page's settings blocked a JavaScript eval (script-src) from being executed because it violates the following directive: "script-src 'self' 'wasm-unsafe-eval'" (Missing 'unsafe-eval')
Uncaught EvalError: call to eval() blocked by CSP
```

A first try with `eval(1+1)` (no quotes) printed `2`: the browser adds
`1+1` first and `eval` returns a number unchanged, running no code. The
test needs a string.

## What I learned

- A CSP without `script-src` uses `default-src` for scripts, and
  `'self'` there is not enough for WebAssembly.
- `'wasm-unsafe-eval'` is the narrow keyword; `'unsafe-eval'` would also
  open `eval()`.
- In nginx, a `location` with its own `add_header` loses every header from
  the server block. A macro that writes all of them avoids silently losing
  the others.
