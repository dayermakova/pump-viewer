"""Immutable AABB tree over DISV polygon bounds, exact predicates in Grid."""
import numpy as np
from pump_viewer.analysis.work import checkpoint


class PolygonIndex:
    def __init__(self, polygons, leaf_size=32):
        self.bounds=np.empty((len(polygons),4),dtype=float)
        for i,p in enumerate(polygons):
            if i%1024==0: checkpoint()
            self.bounds[i,:2]=p.min(axis=0); self.bounds[i,2:]=p.max(axis=0)
        if not len(self.bounds): raise ValueError('Empty spatial index')
        self.centers=(self.bounds[:,:2]+self.bounds[:,2:])/2
        self.leaf_size=max(1,int(leaf_size))
        self.root=self._build(np.arange(len(polygons),dtype=np.int64))
        del self.centers
    def _build(self,ids):
        checkpoint()
        bounds=self.bounds[ids]; lo=bounds[:,:2].min(axis=0); hi=bounds[:,2:].max(axis=0)
        if len(ids)<=self.leaf_size: return lo,hi,ids,None
        axis=int(np.argmax(hi-lo)); mid=len(ids)//2
        ordered=ids[np.argpartition(self.centers[ids,axis],mid)]
        return lo,hi,self._build(ordered[:mid]),self._build(ordered[mid:])
    def point(self,q):
        q=np.asarray(q,float); return self._query(q,q)
    def segment(self,a,b):
        return self._query(np.minimum(a,b),np.maximum(a,b),np.asarray(a,float),np.asarray(b,float))
    def _query(self,lo,hi,a=None,b=None):
        # Expand broad-phase bounds conservatively; exact geometry retains its prior tolerance.
        pad=1e-8*max(1.,float(np.max(self.root[1]-self.root[0])))
        lo=np.asarray(lo)-pad; hi=np.asarray(hi)+pad
        result=[]; stack=[self.root]
        while stack:
            lower,upper,left,right=stack.pop()
            if np.any(upper<lo) or np.any(lower>hi): continue
            if a is not None:
                t0,t1=0.,1.; delta=b-a
                for k in range(2):
                    if delta[k]==0:
                        if not lower[k]-pad<=a[k]<=upper[k]+pad: t0,t1=1.,0.; break
                    else:
                        x,y=sorted(((lower[k]-pad-a[k])/delta[k],(upper[k]+pad-a[k])/delta[k]))
                        t0=max(t0,x); t1=min(t1,y)
                if t0>t1: continue
            if right is not None: stack.extend((left,right)); continue
            bb=self.bounds[left]; mask=np.all(bb[:,2:]>=lo,axis=1)&np.all(bb[:,:2]<=hi,axis=1)
            if a is not None:
                t0=np.zeros(len(bb)); t1=np.ones(len(bb)); delta=b-a
                for k in range(2):
                    if delta[k]==0:
                        mask &= (bb[:,k]-pad<=a[k]) & (a[k]<=bb[:,k+2]+pad)
                    else:
                        x=(bb[:,k]-pad-a[k])/delta[k]; y=(bb[:,k+2]+pad-a[k])/delta[k]
                        t0=np.maximum(t0,np.minimum(x,y)); t1=np.minimum(t1,np.maximum(x,y))
                mask &= t0<=t1
            result.extend(left[mask].tolist())
        return sorted(result)
