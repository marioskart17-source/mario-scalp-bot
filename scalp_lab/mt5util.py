"""order_send wrapper that works with every MetaTrader5 package version.
Some versions want order_send(dict), some order_send(request=dict), newer ones want the fields as keywords (**dict)."""
from __future__ import annotations

_STYLE: list = []          # remembers the style that worked


def order_send(m, req: dict):
    styles = {"positional": lambda: m.order_send(req), "request": lambda: m.order_send(request=req), "fields": lambda: m.order_send(**req)}
    order = list(styles)
    if _STYLE:
        order.remove(_STYLE[0]); order.insert(0, _STYLE[0])
    last = None
    for name in order:
        try:
            r = styles[name]()
        except TypeError:
            continue                                        # this package version does not accept that call style
        last = r
        if r is not None and r.retcode != 10013:
            _STYLE[:] = [name]
            return r
    return last
