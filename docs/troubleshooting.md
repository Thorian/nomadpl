# Troubleshooting

## Choose the right command

`serve` hosts static files or an installed WSGI application. It does not execute
PHP. `host --config PATH` runs the headless multi-site host and its configured
interpreters. `browse URL` starts the loopback browser gateway on the client
computer; it needs Reticulum connectivity to the remote site.

Run `nomadpl --help` and `nomadpl host --help` for command options. Global options
come before the subcommand, for example:

```sh
nomadpl --timeout 300 browse nomadpl://DESTINATION/ --port 8080
nomadpl --rns-config /path/to/reticulum host --config /path/to/host.toml
```

Replace DESTINATION with the 32-character destination printed by the NomadPL
server. A primary identity hash, LXMF address or NomadNet address is different,
even when the same key hosts all three services.

## The browser cannot open the site

Keep the `browse` process running and open its printed HTTP address. The gateway
is local; opening that URL on another computer does not reach this gateway.
Use a different port if 8080 is occupied. If the destination's `.localhost`
hostname does not resolve, map that exact hostname to 127.0.0.1 locally. Keep the
printed hostname when browsing; changing it to localhost fails the gateway's
host check and would lose per-site cookie isolation.

A 502 usually means the Reticulum peer or link failed. A 504 means the request
deadline expired. Confirm the server process is running, its destination is
correct, and both machines have working Reticulum interfaces. Inspect both
process logs. The client retries path discovery within the existing deadline;
an unreachable site still times out. Increasing `--timeout` can help a slow link
but cannot repair a missing route or wrong destination.

A 421 indicates a mismatched gateway Host. A 403 mentioning cross-origin access
means another browser origin tried to use the local gateway. Open the printed
address directly. For another destination, start its own gateway and hostname.

## PHP forms do not work

Use `php-cgi`, not the PHP CLI executable. Confirm the executable is installed
and listed in the interpreter's command array. On Windows, use its absolute path.
Enable that interpreter in the site's protocol settings and register the `.php`
suffix. Check configuration before restarting:

```sh
nomadpl host --config /path/to/host.toml --check
```

This check validates configuration and executable availability; it does not run
a PHP request. A 502 can mean malformed CGI output, an interpreter failure or an
output limit. A 504 means the interpreter exceeded script_timeout. Consult the
service logs and PHP's configured error log. Keep display_errors disabled on
public sites. CGI output needs headers, a blank line and the response body.

NomadPL passes raw form bodies and content types; PHP parses them using its own
post_max_size, upload_max_filesize and related settings. Those settings apply
alongside NomadPL's request limit. NomadNet fields use the mappings in the
[hosting guide](hosting.md); native pages must return Micron rather than HTML.

## An identified page returns 403

Start the browser gateway with `--identity /private/path/client.identity` to use
an existing key. Identification applies to all requests through that gateway.
An allowlist contains primary identity hashes, one per line, rather than LXMF or
site destination hashes. Headers and form fields cannot identify a visitor.
Empty, malformed or unreadable allowlists deny access. Keep private state and
keys outside public roots.

## Downloads fail or return 413

The default uncompressed response-body limit is 16 MiB. Compression saves network
bytes but does not raise this limit. Static files can be larger: use HEAD for
size and ETag, then single byte ranges smaller than the response limit. Check
206 and Content-Range for every chunk and verify the complete checksum. A 416
means the requested range does not overlap the file. A stale If-Range can cause
a full response, which may itself exceed the limit and return 413.

Dynamic WSGI and interpreter output must fit in one response; they do not gain
automatic range support. Library integrations can configure `Limits`, but large
values also increase buffering and memory use. WebSockets, streaming and chunked
uploads are not supported.

## A newly added NomadNet page is missing

Restart the headless host after adding or removing native page files or changing
configuration. NomadNet paths are registered at startup. Editing the contents of
an existing registered page does not need a restart. NomadPL static paths are
resolved on each request. Preserve the same state directory and identity files
when restarting so bookmarks continue to work.
