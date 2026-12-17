"""Repeatable panel grid templates in Japanese reading order."""
from .core import MangaError

def make_layout(rows, margin=0.055,gutter=0.025,row_weights=None,column_weights=None):
    if not rows or len(rows)>12 or any(type(x) is not int or not 1<=x<=10 for x in rows):
        raise MangaError("rows must contain 1–12 row counts of 1–10 panels each")
    if not 0<=margin<0.4 or not 0<=gutter<0.2:
        raise MangaError("Invalid margin or gutter")
    rw=row_weights if row_weights is not None else [1.0]*len(rows)
    cw=column_weights if column_weights is not None else [[1.0]*n for n in rows]
    if len(rw)!=len(rows) or len(cw)!=len(rows) or any(len(w)!=n for w,n in zip(cw,rows)):
        raise MangaError("Weights must match row/column counts")
    if any(not 0<x<10000 for x in rw) or any(not 0<x<10000 for row in cw for x in row):
        raise MangaError("All weights must be positive finite numbers")
    height=1-2*margin-gutter*(len(rows)-1)
    if height<=0: raise MangaError("Not enough space for rows")
    y=margin;panels=[]
    for n,r,weights in zip(rows,rw,cw):
        h=height*r/sum(rw)
        available=1-2*margin-gutter*(n-1)
        if available<=0: raise MangaError("Not enough space for columns")
        right=1-margin
        for weight in weights:
            w=available*weight/sum(weights)
            order=len(panels)+1
            panels.append({"id":f"panel{order:02d}","order":order,"rect":[round(right-w,8),round(y,8),round(w,8),round(h,8)]})
            right-=w+gutter
        y+=h+gutter
    return {"reading_order":"top-to-bottom, right-to-left per row","panels":panels}
