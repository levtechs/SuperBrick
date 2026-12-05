"""Offline construction planning and deterministic CPU ray-cast studio previews.
Never edits the input model. Requires the installed CAD bench resources and PIL.
"""
import sys, json, math, html, os, ctypes
from pathlib import Path
import numpy as np
from PIL import Image, ImageDraw


def progress(text):
    print(json.dumps({"progress": text}), flush=True)


class Rays:
    def __init__(self, triangles, colors):
        self.tri = np.asarray(triangles, dtype=np.float64)
        self.colors = np.asarray(colors, dtype=np.float64)
        self.a = self.tri[:, 0]
        self.e1 = self.tri[:, 1] - self.a
        self.e2 = self.tri[:, 2] - self.a
        n = np.cross(self.e1, self.e2)
        self.norm = n / np.maximum(np.linalg.norm(n, axis=1)[:, None], 1e-12)
        self.native=None;self.native_scene=None
        path=os.environ.get('CAD_RAY_LIBRARY')
        if path and Path(path).is_file():
            dll=ctypes.CDLL(path);ptr=ctypes.POINTER(ctypes.c_double)
            dll.cad_rays_build.argtypes=[ptr,ctypes.c_int];dll.cad_rays_build.restype=ctypes.c_void_p
            dll.cad_rays_cast.argtypes=[ctypes.c_void_p,ptr,ptr,ctypes.c_int,ptr,ctypes.POINTER(ctypes.c_longlong)]
            dll.cad_rays_free.argtypes=[ctypes.c_void_p]
            self.tri=np.ascontiguousarray(self.tri)
            self.native_scene=dll.cad_rays_build(self.tri.ctypes.data_as(ptr),len(self.tri))
            if self.native_scene:self.native=dll;return
        centers = self.tri.mean(axis=1)
        def build(ids):
            lo = self.tri[ids].min(axis=(0, 1)); hi = self.tri[ids].max(axis=(0, 1))
            if len(ids) <= 8:
                return lo, hi, ids, None
            axis = np.ptp(centers[ids], axis=0).argmax()
            ids = ids[np.argsort(centers[ids, axis], kind="stable")]
            mid = len(ids) // 2
            return lo, hi, build(ids[:mid]), build(ids[mid:])
        self.root = build(np.arange(len(self.tri)))

    def inside(self,points,directions):
        if self.native is None or not hasattr(self.native,'cad_rays_inside'):return None
        ptr=ctypes.POINTER(ctypes.c_double);byte=ctypes.POINTER(ctypes.c_ubyte)
        self.native.cad_rays_inside.argtypes=[ctypes.c_void_p,ptr,ctypes.c_int,ptr,ctypes.c_int,byte]
        points=np.ascontiguousarray(points,dtype=np.float64);directions=np.ascontiguousarray(directions,dtype=np.float64);out=np.zeros(len(points),dtype=np.uint8)
        self.native.cad_rays_inside(self.native_scene,points.ctypes.data_as(ptr),len(points),directions.ctypes.data_as(ptr),len(directions),out.ctypes.data_as(byte))
        return out.astype(bool)

    def cast(self, origins, directions, limit=None):
        count = len(origins)
        best = np.full(count, np.inf) if limit is None else np.array(limit, dtype=float)
        hit = np.full(count, -1, dtype=int)
        if self.native is not None:
            ptr=ctypes.POINTER(ctypes.c_double)
            origins=np.ascontiguousarray(origins,dtype=np.float64);directions=np.ascontiguousarray(directions,dtype=np.float64)
            self.native.cad_rays_cast(self.native_scene,origins.ctypes.data_as(ptr),directions.ctypes.data_as(ptr),count,best.ctypes.data_as(ptr),hit.ctypes.data_as(ctypes.POINTER(ctypes.c_longlong)))
            return best,hit
        inv = np.divide(1., directions, out=np.full_like(directions, 1e30), where=np.abs(directions)>1e-14)
        def visit(node, rays):
            if not len(rays): return
            lo, hi, left, right = node
            t0 = (lo-origins[rays])*inv[rays]; t1 = (hi-origins[rays])*inv[rays]
            near = np.maximum(np.minimum(t0,t1).max(axis=1), 0.)
            far = np.minimum(np.maximum(t0,t1).min(axis=1), best[rays])
            rays = rays[far >= near]
            if not len(rays): return
            if right is not None:
                visit(left, rays); visit(right, rays); return
            # Bounded ray packets prevent large temporary ray x triangle arrays.
            for start in range(0, len(rays), 4096):
                rr = rays[start:start+4096]
                p = np.cross(directions[rr,None,:], self.e2[left][None,:,:])
                det = np.einsum('ijk,jk->ij',p,self.e1[left])
                reciprocal = np.divide(1.,det,out=np.zeros_like(det),where=np.abs(det)>1e-10)
                tv = origins[rr,None,:]-self.a[left][None,:,:]
                u = np.einsum('ijk,ijk->ij',tv,p)*reciprocal
                q = np.cross(tv,self.e1[left][None,:,:])
                v = np.einsum('ik,ijk->ij',directions[rr],q)*reciprocal
                t = np.einsum('jk,ijk->ij',self.e2[left],q)*reciprocal
                valid = (np.abs(det)>1e-10)&(u>=-1e-8)&(v>=-1e-8)&(u+v<=1+1e-8)&(t>1e-4)&(t<best[rr,None])
                t = np.where(valid,t,np.inf)
                col = t.argmin(axis=1); distance = t[np.arange(len(rr)),col]
                take = np.isfinite(distance)
                best[rr[take]]=distance[take]; hit[rr[take]]=left[col[take]]
        visit(self.root,np.arange(count))
        return best,hit

    def __del__(self):
        if getattr(self,'native',None) is not None and self.native_scene:self.native.cad_rays_free(self.native_scene)


def studio_scene(refs,lib):
    import render
    triangles=[]; colors=[];corners=[];cache={}
    for ref in refs:
        g=lib.geom(ref.name,'std')
        triangles.append(g.tris @ ref.rot.T + ref.pos)
        colors.append(render._code_rgb(lib.colors,g.tcol,ref.color))
        if ref.name not in cache:
            tri=np.asarray(g.tris,dtype=float);face=np.cross(tri[:,1]-tri[:,0],tri[:,2]-tri[:,0]);face/=np.maximum(np.linalg.norm(face,axis=1)[:,None],1e-12)
            _,index=np.unique(np.round(tri.reshape(-1,3),5),axis=0,return_inverse=True)
            adjacency=[[] for _ in range(int(index.max())+1)]
            for i,vertex in enumerate(index):adjacency[vertex].append(i//3)
            smooth=np.empty((len(tri),3,3))
            for i,vertex in enumerate(index):
                normal=face[i//3];near=face[adjacency[vertex]];d=near@normal;near=near[np.abs(d)>.8]*np.sign(d[np.abs(d)>.8])[:,None]
                n=near.sum(axis=0);smooth[i//3,i%3]=n/max(np.linalg.norm(n),1e-12)
            cache[ref.name]=smooth
        corners.append(cache[ref.name]@ref.rot.T)
    tri=np.concatenate(triangles); col=np.concatenate(colors)
    if not len(tri): raise ValueError('No renderable triangles')
    bvh=Rays(tri,col)
    bvh.corner_normals=np.concatenate(corners)
    return bvh

def surface_normals(bvh,ids,points):
    tv=points-bvh.a[ids];a=bvh.e1[ids];b=bvh.e2[ids]
    aa=np.sum(a*a,axis=1);ab=np.sum(a*b,axis=1);bb=np.sum(b*b,axis=1);ta=np.sum(tv*a,axis=1);tb=np.sum(tv*b,axis=1)
    det=aa*bb-ab*ab;u=np.divide(bb*ta-ab*tb,det,out=np.zeros_like(det),where=np.abs(det)>1e-15);v=np.divide(aa*tb-ab*ta,det,out=np.zeros_like(det),where=np.abs(det)>1e-15)
    n=bvh.corner_normals[ids];value=n[:,0]*(1-u-v)[:,None]+n[:,1]*u[:,None]+n[:,2]*v[:,None]
    return value/np.maximum(np.linalg.norm(value,axis=1)[:,None],1e-12)

def environment(d):
    # Two rectangular studio softboxes, reflected in dielectric plastic.
    den=np.maximum(-d[:,1],1e-5);x=d[:,0]/den;z=d[:,2]/den
    key=(d[:,1]<-.1)&(np.abs(x+1.0)<.65)&(np.abs(z+.7)<1.35)
    fill=(d[:,1]<-.1)&(np.abs(x-1.3)<.45)&(np.abs(z-.2)<1.5)
    return np.where(key,3.4,np.where(fill,2.1,.42))[:,None]*np.ones((1,3))

def studio(refs, lib, out, size=1024, az=-35, el=28, samples=4, scene=None):
    bvh=scene if scene is not None else studio_scene(refs,lib)
    tri=bvh.tri;col=bvh.colors
    lo=tri.min(axis=(0,1)); hi=tri.max(axis=(0,1)); center=(lo+hi)/2
    radius=max(np.linalg.norm(hi-lo)/2,20.)
    az,el=np.radians([az,el]); eye_dir=np.array([math.sin(az)*math.cos(el),-math.sin(el),-math.cos(az)*math.cos(el)])
    forward=-eye_dir; right=np.cross(forward,[0.,-1.,0.]); right/=np.linalg.norm(right); up=np.cross(right,forward)
    corners=np.array([[x,y,z] for x in [lo[0],hi[0]] for y in [lo[1],hi[1]] for z in [lo[2],hi[2]]])-center
    span=max(np.ptp(corners@right),np.ptp(corners@up))*1.32
    span=max(span,40.)
    result=np.zeros((size*size,3)); floor=hi[1]+.1
    rng=np.random.default_rng(20261111)
    for sample in range(samples):
        progress(f'Ray casting {Path(out).name}: sample {sample+1}/{samples}')
        yy,xx=np.mgrid[:size,:size]; jitter=rng.random(2) if samples>1 else [.5,.5]
        origins=center+eye_dir*radius*4+((xx.ravel()+jitter[0])/size-.5)[:,None]*span*right+(.5-(yy.ravel()+jitter[1])/size)[:,None]*span*up
        dirs=np.tile(forward,(len(origins),1)); t,ids=bvh.cast(origins,dirs)
        ft=(floor-origins[:,1])/forward[1]
        ground=(ft>0)&((ids<0)|(ft<t)); obj=(ids>=0)&~ground
        color=np.ones((len(origins),3)); points=np.zeros_like(origins); normals=np.tile([0.,-1.,0.],(len(origins),1))
        points[ground]=origins[ground]+ft[ground,None]*dirs[ground]
        points[obj]=origins[obj]+t[obj,None]*dirs[obj]
        normals[obj]=surface_normals(bvh,ids[obj],points[obj])
        back=(normals@forward)>0; normals[back]*=-1
        active=np.where(ground|obj)[0]
        visibility=np.zeros(len(active))
        for light_sample in range(4):
            light=center+radius*np.array([-2.5,-4.,-3.])+rng.uniform(-.25,.25,3)*radius
            vectors=light-points[active]; distance=np.linalg.norm(vectors,axis=1); ld=vectors/distance[:,None]
            _,shadow=bvh.cast(points[active]+normals[active]*.06,ld,distance-.1)
            visibility+=np.where(shadow<0,1.,.18)/4
        lambert=np.maximum(0.,np.sum(normals[active]*ld,axis=1))
        shade=.55+.45*lambert*visibility
        color[active]=shade[:,None]
        color[obj]*=(col[ids[obj]]/255.)**2.2
        halfvec=ld-forward;halfvec/=np.maximum(np.linalg.norm(halfvec,axis=1)[:,None],1e-9)
        ndh=np.clip(np.sum(normals[active]*halfvec,axis=1),0,1)
        ndv=np.clip(normals[active]@(-forward),.001,1);ndl=np.clip(lambert,.001,1)
        alpha2=.22**4;distribution=alpha2/(math.pi*(ndh*ndh*(alpha2-1)+1)**2)
        k=(.22+1)**2/8;geometry=(ndv/(ndv*(1-k)+k))*(ndl/(ndl*(1-k)+k))
        specular=.04*distribution*geometry/(4*ndv*ndl)*lambert*visibility*3
        color[active]+=specular[:,None]
        # Trace a rough glossy reflection; use Schlick dielectric Fresnel rather than tinting highlights.
        oi=np.where(obj)[0]
        if len(oi):
            n=normals[oi];reflection=dirs[oi]-2*np.sum(dirs[oi]*n,axis=1)[:,None]*n
            noise=rng.normal(size=(1,3))*.025;reflection+=noise;reflection/=np.linalg.norm(reflection,axis=1)[:,None]
            rt,ri=bvh.cast(points[oi]+n*.08,reflection)
            reflected=environment(reflection);rh=ri>=0
            if rh.any():reflected[rh]=(col[ri[rh]]/255.)**2.2*.7
            fresnel=.04+.96*(1-np.clip(np.sum(n*(-dirs[oi]),axis=1),0,1))**5
            color[oi]=color[oi]*(1-fresnel[:,None])+reflected*fresnel[:,None]
        # Floor shadows fade away from the model, preserving a white studio background.
        color[ground]=(.82+.18*visibility[np.isin(active,np.where(ground)[0])])[:,None]
        result+=np.maximum(color,0)
    image=result/samples
    Image.fromarray(np.uint8(np.clip(image,0,1).reshape(size,size,3)**(1/2.2)*255)).save(out)


def cull_stud_tests(physics):
    """Exact stud-cylinder occupancy, testing only studs near the queried points.

    The bench loops over every stud of a part for each query; a 32x32
    baseplate has 1024, which dominated planning time."""
    Shape=physics.Shape
    if getattr(Shape.inside,'_culled',False):return
    original=Shape.inside
    def inside(self,P,studs=True,shrink=0.0):
        if not studs or len(self.studs)<=16:return original(self,P,studs,shrink)
        out=original(self,P,False,shrink);P=physics._f(P)
        if len(P)==0:return out
        S=np.asarray(self.studs,dtype=float);D=np.asarray(self.sdir,dtype=float)
        reach=physics.STUD_H+physics.STUD_R+1
        near=np.all((S>=P.min(0)-reach)&(S<=P.max(0)+reach),axis=1)
        for s,d in zip(S[near],D[near]):
            q=P-s;t=q@d;r2=(q*q).sum(1)-t*t
            out|=(t>physics.EPS)&(t<physics.STUD_H-physics.EPS)&(r2<(physics.STUD_R-physics.EPS)**2)
        return out
    inside._culled=True;Shape.inside=inside


REPEAT_LIMIT=240


class Congruence:
    """Proper rigid matches between sets of placed parts.

    Two sets are the same build when one rotation and translation carries
    every part onto a part of the same name and colour with identical
    geometry. Only proper rotations are tried, so a mirror-image copy matches
    only when the parts' own symmetry makes it the same build."""
    def __init__(self,refs,lib,tolerance=.35):
        import itertools
        self.refs=refs;self.lib=lib;self.tolerance=tolerance;self.shapes={};self.cache={}
        rotations=[]
        for perm in itertools.permutations(range(3)):
            for signs in itertools.product((1.,-1.),repeat=3):
                m=np.zeros((3,3))
                for row,(col,sign) in enumerate(zip(perm,signs)):m[row,col]=sign
                if np.linalg.det(m)>0:rotations.append(m)
        self.CUBE=rotations
    def kind(self,ids):
        return tuple(sorted((self.refs[i].name,int(self.refs[i].color)) for i in ids))
    def shape(self,name):
        if name not in self.shapes:
            try:g=self.lib.geom(name,'low');v=g.tris.reshape(-1,3)
            except KeyError:v=np.zeros((0,3))
            v=np.unique(np.round(v,3),axis=0) if len(v) else np.zeros((1,3))
            try:
                from scipy.spatial import cKDTree
                tree=cKDTree(v)
            except ImportError:
                class tree:
                    def query(points,v=v):
                        return np.array([np.min(np.linalg.norm(v-q,axis=1)) for q in points]),None
            self.shapes[name]=(v,v.mean(0),tree)
        return self.shapes[name]
    def center(self,i):
        p=self.refs[i];return p.rot@self.shape(p.name)[1]+p.pos
    def same_shape(self,i,j,R,t):
        """Part i carried by (R,t) occupies exactly part j's geometry."""
        a,b=self.refs[i],self.refs[j];v,_,_=self.shape(a.name);_,_,tree=self.shape(b.name)
        local=((v@a.rot.T+a.pos)@R.T+t-b.pos)@b.rot
        return bool(np.max(tree.query(local)[0])<=self.tolerance)
    def match(self,A,B):
        """Return ({a: b}, R, t) carrying the parts A onto B, or None."""
        A,B=list(A),list(B)
        if len(A)!=len(B) or self.kind(A)!=self.kind(B):return None
        key=(tuple(sorted(A)),tuple(sorted(B)))
        if key in self.cache:return self.cache[key]
        from collections import Counter
        name=lambda i:(self.refs[i].name,int(self.refs[i].color))
        counts=Counter(name(i) for i in A)
        a=min(A,key=lambda i:(counts[name(i)],-len(self.shape(self.refs[i].name)[0]),i))
        centers={j:self.center(j) for j in B};result=None
        for b in [j for j in B if name(j)==name(a)]:
            tried=[]
            for G in self.CUBE:
                R=self.refs[b].rot@G@self.refs[a].rot.T
                if any(np.allclose(R,x,atol=1e-4) for x in tried):continue
                tried.append(R);t=centers[b]-R@self.center(a)
                if not self.same_shape(a,b,R,t):continue
                mapping={};used=set();ok=True
                for i in sorted(A,key=lambda i:i!=a):
                    target=R@self.center(i)+t
                    found=[j for j in B if j not in used and name(j)==name(i) and np.linalg.norm(centers[j]-target)<=self.tolerance*2]
                    found=[j for j in found if self.same_shape(i,j,R,t)]
                    if not found:ok=False;break
                    mapping[i]=found[0];used.add(found[0])
                if ok:result=(mapping,R,t);break
            if result:break
        self.cache[key]=result
        return result


class Contact:
    """A placement against touching parts where no connector was recognised."""
    type='contact';axis=None;male=None;ia=None;ib=None


def assembly_plan(refs, lib, warnings=None, links_out=None, paths=None):
    submodels=paths
    import physics, snaps
    cull_stud_tests(physics)
    try:
        from cad_contact_policy import contact_review, blocking_relation, review_reason, refine_relation, curved_clip_matches
    except ModuleNotFoundError:
        sys.path.insert(0,str(Path(__file__).resolve().parent))
        from cad_contact_policy import contact_review, blocking_relation, review_reason, refine_relation, curved_clip_matches
    if warnings is None:warnings=[]
    bodies=[physics.Body(physics.get_shape(r.name),r.rot,r.pos) for r in refs]
    links={}; errors=[]
    order=sorted(range(len(bodies)),key=lambda i: bodies[i].flo[0])
    for at,a in enumerate(order):
        for b in order[at+1:]:
            if bodies[b].flo[0]>bodies[a].fhi[0]+1: break
            if np.any(bodies[a].flo>bodies[b].fhi+1) or np.any(bodies[b].flo>bodies[a].fhi+1): continue
            x,y=sorted((a,b));rel=physics.relation(bodies[x],bodies[y])
            rel=refine_relation(bodies[x],bodies[y],rel,physics.COLLIDE_MIN)
            if contact_review(rel,physics.COLLIDE_MIN):
                warnings.append(f'Pieces {x+1} ({refs[x].name}) and {y+1} ({refs[y].name}): '+review_reason(rel))
            if blocking_relation(rel,physics.COLLIDE_MIN):
                why=[c.reason for c in rel.conflicts]
                if rel.overlap>=physics.COLLIDE_MIN:why.insert(0,f'solid overlap {rel.overlap:.2f} LDU³ after connector keep-outs')
                errors.append(f'Pieces {x+1} ({refs[x].name}) and {y+1} ({refs[y].name}): '+ '; '.join(why))
            matches=physics.snap_links(bodies[x],bodies[y])[0]+curved_clip_matches(bodies[x],bodies[y],rel)
            if matches: links[(x,y)]=matches
    if links_out is not None:links_out.update(links)
    if errors: return [],errors,[]
    # A set can contain independent accessories or an unseated subassembly.
    # Plan each connected component; never invent a joining operation.
    def connection_components():
        adjacency={i:set() for i in range(len(refs))}
        for a,b in links:adjacency[a].add(b);adjacency[b].add(a)
        unseen=set(adjacency);found=[]
        while unseen:
            reached={min(unseen)};pending=list(reached)
            while pending:
                for j in adjacency[pending.pop()]:
                    if j not in reached:reached.add(j);pending.append(j)
            unseen-=reached;found.append(sorted(reached))
        return sorted(found,key=lambda c:(-len(c),min(c)))
    components=connection_components()
    if len(components)>1:
        # A small piece with no recognised connector that is wedged against
        # the model (a tile on offset SNOT edges, an arch resting on bricks)
        # is placed by contact; it is not a separate accessory.
        main=set(components[0]);placed=[]
        for component in components[1:]:
            if len(component)>4:continue
            touching=[(i,j) for i in component for j in main if not (np.any(bodies[i].flo>bodies[j].fhi+.5) or np.any(bodies[j].flo>bodies[i].fhi+.5))]
            touching=[(i,j) for i,j in touching if (lambda rel:rel is not None and rel.contact)(physics.relation(bodies[i],bodies[j]))]
            for i,j in touching:links[tuple(sorted((i,j)))]=[Contact()]
            if touching:placed+=component
        if placed:
            warnings.append('No connector was recognised for '+', '.join(f'piece {i+1} ({refs[i].name})' for i in sorted(placed))+('; it is placed against the parts it touches. Check that it is held' if len(placed)==1 else '; they are placed against the parts they touch. Check that they are held')+' in the finished model.')
            components=connection_components()
    adjacency={i:set() for i in range(len(refs))}
    for a,b in links:adjacency[a].add(b);adjacency[b].add(a)
    if len(components)>1:
        warnings.append(f'The saved model has {len(components)} independent connection components (sizes '+', '.join(str(len(c)) for c in components)+'). These are built separately; no unconfirmed joining step is invented. Check intended joints before treating this as one connected assembly.')
        steps=[];groups=[]
        for number,component in enumerate(components,1):
            local,issues,subgroups=assembly_plan([refs[i] for i in component],lib,warnings)
            offset=len(groups)
            if issues:return [],[f'Independent assembly {number}: '+issue for issue in issues],groups+[[component[i] for i in g] for g in subgroups]
            groups.extend([[component[i] for i in g] for g in subgroups])
            for step in local:
                step=dict(step,group=step['group']+offset,component=number)
                step['visible']=[component[i] for i in step['visible']];step['added']=[component[i] for i in step['added']];steps.append(step)
        return steps,[],groups
    # Ordinary stud stacks form subbuilds; side studs and articulated interfaces are boundaries.
    parent=list(range(len(refs)))
    def root(x):
        while parent[x]!=x: x=parent[x]
        return x
    for (a,b),matches in links.items():
        # A conventional stack can itself be tilted: classify in both parts'
        # frames, not the global Y direction. Side-stud and joint interfaces
        # remain explicit boundaries.
        if all(m.type in ('stud','tube') and
               abs(float(np.dot(m.axis,refs[a].rot[:,1])))>.98 and
               abs(float(np.dot(m.axis,refs[b].rot[:,1])))>.98 for m in matches): parent[root(b)]=root(a)
    groups={}
    for i in range(len(refs)): groups.setdefault(root(i),[]).append(i)
    groups=sorted(groups.values(),key=lambda g:(-max(bodies[i].fhi[1] for i in g),min(g)))
    sweep_cache={};clearances={};partials={};blocked_by={}
    LO=np.stack([b.flo for b in bodies]);HI=np.stack([b.fhi for b in bodies])
    partners={i:[] for i in range(len(refs))}
    for (a,b),ms in links.items():
        for m in ms:partners[a].append((b,a,b,m));partners[b].append((a,a,b,m))
    joints=any(m.type in ('hinge','ball','turntable') for ms in links.values() for m in ms)
    def unit_vector(v):
        v=np.asarray(v,dtype=float);return v/np.linalg.norm(v)
    def dkey(direction):return tuple(round(float(x),6)+0. for x in direction)
    def staging(parts,withdraw):return clearances.get((tuple(sorted(parts)),dkey(withdraw)))
    def up_of(ids):
        # A subbuild is laid flat on its own stud axis: the direction its
        # internal studs point, not necessarily world up.
        # The axis most studs point along wins outright; a few tilted
        # pieces must not tip the whole build off true.
        ids=set(ids);votes=[]
        for i in ids:
            for j,a,b,m in partners[i]:
                if j not in ids or i!=a or m.type not in ('stud','tube') or m.axis is None:continue
                male,female=(a,b) if m.male=='a' else (b,a)
                axis=unit_vector(m.axis);sign=np.sign(float(axis@(refs[female].pos-refs[male].pos))) or 1.
                votes.append(sign*axis)
        if not votes:return np.array([0.,-1.,0.])
        votes=np.array(votes);agree=(votes@votes.T)>.99
        return unit_vector(votes[agree[int(np.argmax(agree.sum(1)))]].sum(0))
    def base_of(ids):
        """The piece laid down first: the largest piece at the bottom."""
        ids=list(ids);up=up_of(ids)
        corners=lambda i:np.array([[x,y,z] for x in (LO[i,0],HI[i,0]) for y in (LO[i,1],HI[i,1]) for z in (LO[i,2],HI[i,2])])
        height={i:float(np.min(corners(i)@up)) for i in ids};bottom=min(height.values())
        def footprint(i):
            size=HI[i]-LO[i];return float(np.prod(size)/max(float(abs(size@up)),1.))
        # Only pieces that rest on the table qualify: one a plate higher
        # would make everything under it go in from below.
        return max((i for i in ids if height[i]<=bottom+2),key=lambda i:(round(footprint(i),3),-i))
    # A press-fit cylinder (stud, pin, axle, bar) only lets go along its axis.
    AXIAL=('stud','side-stud','tube','pin-hole','axle-hole','axle-axlehole','bar')
    def withdrawal_directions(moving,fixed):
        boundary=[(a,b,m) for i in moving for j,a,b,m in partners[i] if fixed[j]]
        if not boundary:return []
        axial=[unit_vector(m.axis) for a,b,m in boundary if m.type in AXIAL and m.axis is not None and np.linalg.norm(m.axis)>1e-8]
        if axial:
            if any(abs(float(axial[0]@v))<.999 for v in axial[1:]):return []
            candidates=[axial[0],-axial[0]]
        else:
            candidates=[]
            for a,b,m in boundary:
                if m.type=='contact':
                    candidates+=[np.array(v,dtype=float) for v in ((0,-1,0),(0,1,0),(1,0,0),(-1,0,0),(0,0,1),(0,0,-1))];continue
                # Clip openings are radial to their bar axis. Explore the
                # actual connector frames as well as the joint axis.
                axes=([m.axis] if m.axis is not None else [])+[bodies[a].conns[m.ia].frame[:,k] for k in range(3)]+[bodies[b].conns[m.ib].frame[:,k] for k in range(3)]
                candidates+=[s*np.asarray(x,dtype=float) for x in axes for s in (1,-1)]
        directions=[]
        for d in candidates:
            if np.linalg.norm(d)<1e-8:continue
            d=unit_vector(d)
            if not any(float(d@v)>.999 for v in directions):directions.append(d)
        directions.sort(key=lambda d:round(float(d[1]),6))  # prefer lifting off upward
        return directions
    def sweep(moving,direction,fixed,distance):
        """Bounded 4-LDU sampled withdrawal; not a continuous collision proof."""
        key_d=dkey(direction);shift=4.
        for shift in np.arange(4,distance+4,4):
            touching=False
            for i in moving:
                lo=LO[i]+direction*shift;hi=HI[i]+direction*shift
                nearby=np.flatnonzero(fixed&np.all(lo<=HI+1,axis=1)&np.all(LO<=hi+1,axis=1));moved=None
                for j in nearby:
                    key=(i,int(j),key_d,float(shift))
                    if key not in sweep_cache:
                        if moved is None:moved=physics.Body(bodies[i].shape,refs[i].rot,refs[i].pos+direction*shift)
                        rel=physics.relation(moved,bodies[j])
                        if rel and rel.overlap>=physics.COLLIDE_MIN:
                            rel=refine_relation(moved,bodies[j],rel,physics.COLLIDE_MIN)
                        # Intermediate withdrawal need not remain seated.
                        obstructs=bool(rel and (rel.overlap>=physics.COLLIDE_MIN or any('not pressed home' not in c.reason for c in rel.conflicts)))
                        why=(f'overlap {rel.overlap:.3f} LDU³' if rel.overlap>=physics.COLLIDE_MIN else '; '.join(c.reason for c in rel.conflicts)) if obstructs else ''
                        if len(sweep_cache)>400000:sweep_cache.clear()
                        sweep_cache[key]=(obstructs,why,bool(rel and rel.contact))
                    obstructs,why,touch=sweep_cache[key];touching|=touch
                    if obstructs:return False,float(shift),int(j),f'piece {i+1} ({refs[i].name}) against {j+1} ({refs[j].name}) at {shift:g} LDU withdrawal: {why}'
            # Insertion starts from a nearby free staging pose, not at
            # infinity through unrelated parts of the model.
            if not touching and shift>=8:break
        return True,float(shift),None,''
    def articulation(nodes,neighbors):
        cuts=set();entered={};low={};clock=0
        for start in sorted(nodes):
            if start in entered:continue
            entered[start]=low[start]=clock;clock+=1;children=0
            stack=[(start,None,iter(sorted(neighbors[start]&nodes)))]
            while stack:
                u,parent,pending=stack[-1];advanced=False
                for v in pending:
                    if v==parent:continue
                    if v in entered:low[u]=min(low[u],entered[v]);continue
                    entered[v]=low[v]=clock;clock+=1
                    if u==start:children+=1
                    stack.append((v,u,iter(sorted(neighbors[v]&nodes))));advanced=True;break
                if advanced:continue
                stack.pop()
                if parent is not None:
                    low[parent]=min(low[parent],low[u])
                    if parent!=start and low[u]>=entered[parent]:cuts.add(parent)
            if children>1:cuts.add(start)
        return cuts
    # Reverse disassembly verifies sampled straight-line insertion clearance.
    # When single pieces lock each other, a connected cluster is lifted out
    # together and becomes its own checked subbuild.
    def peel(units,scope,root=None,build=None,tight=False):
        units=[tuple(sorted(u)) for u in units]
        owner={i:u for u,unit in enumerate(units) for i in unit}
        neighbors={u:{owner[j] for i in unit for j in adjacency[i] if j in owner and owner[j]!=u} for u,unit in enumerate(units)}
        centers={u:np.mean([refs[i].pos for i in unit],axis=0) for u,unit in enumerate(units)}
        tops={u:min(float(LO[i,1]) for i in unit) for u,unit in enumerate(units)}
        present=np.zeros(len(refs),dtype=bool);present[list(owner)]=True
        everything=list(owner);distance=float(np.max(HI[everything].max(0)-LO[everything].min(0)))+40
        remaining=set(range(len(units)));reverse=[];blocked=[];legal={};last=None
        # Which units sit on the studs of which: courses are finished before
        # the next one starts, so in reverse the uncovered units go first.
        up=up_of(everything);covers={u:set() for u in range(len(units))}
        for u,unit in enumerate(units):
            for i in unit:
                for j,a,b,m in partners[i]:
                    if j not in owner or owner[j]==u or m.type not in ('stud','tube') or m.axis is None:continue
                    if (a if m.male=='a' else b)==i and abs(float(unit_vector(m.axis)@up))>.9:covers[u].add(owner[j])
        # Units in one course: same top height and touching side by side.
        ulo=np.array([LO[list(unit)].min(0) for unit in units]);uhi=np.array([HI[list(unit)].max(0) for unit in units])
        top=np.maximum(ulo*up,uhi*up).sum(1)
        touching=np.all((ulo[:,None]<=uhi[None]+1.)&(ulo[None]<=uhi[:,None]+1.),axis=2)&(np.abs(top[:,None]-top[None])<=1.)
        np.fill_diagonal(touching,False);course={u:set(np.flatnonzero(touching[u]).tolist()) for u in range(len(units))}
        # Units lying on the table: they may be put down loose and joined by
        # a later piece that bridges them, as the bottom course of a base is.
        corner=np.array([[x,y,z] for x in (0,1) for y in (0,1) for z in (0,1)],dtype=bool)
        lowest=lambda i:float(np.min(np.where(corner,HI[i],LO[i])@up))
        floor_of={u:min(lowest(i) for i in unit) for u,unit in enumerate(units)}
        table=min(floor_of.values());ground={u for u,h in floor_of.items() if h<=table+2}
        def strands_ok(u):
            # Removing u (read forward: adding it last) may leave loose
            # pieces behind only if they all rest on the table.
            parts=pieces(remaining-{u})
            if len(parts)<=1:return True
            if tight:return False
            main=next((p for p in parts if root in p),None) if root is not None else max(parts,key=lambda p:(sum(len(units[v]) for v in p),-min(p)))
            return all(p<=ground for p in parts if p is not main)
        def clear(moving,direction,fixed,obstructions):
            path=(moving,dkey(direction))
            if path in legal:return True,None
            cached=blocked_by.get(path)
            if cached is not None and fixed[cached[0]]:
                if len(obstructions)<3:obstructions.append(cached[1])
                return False,cached[0]
            ok,shift,j,detail=sweep(moving,direction,fixed,distance)
            if ok:legal[path]=shift;clearances[path]=shift;return True,None
            blocked_by[path]=(j,detail)
            if len(obstructions)<3:obstructions.append(detail)
            return False,j
        def attempt(moving,obstructions,tier=None):
            fixed=present.copy();fixed[list(moving)]=False
            directions=withdrawal_directions(moving,fixed)
            if not directions and not any(fixed[j] for i in moving for j,a,b,m in partners[i]):directions=[up]
            for direction in sorted(directions,key=lambda d:-float(d@up)):
                if tier is not None and float(direction@up)<=tier:continue
                if clear(moving,direction,fixed,obstructions)[0]:return direction
            return None
        def priority(u):
            if last is None:return (False,bool(covers[u]&remaining),False,0,0.,len(units[u]),tops[u],units[u][0])
            members,center=last;distance=float(np.linalg.norm(centers[u]-center))
            region=0 if neighbors[u]&members else 1 if distance<=80 else 2
            along=not any(u in course[m] for m in members)
            return (region>1 and along,bool(covers[u]&remaining),along,region,round(distance,4),len(units[u]),tops[u],units[u][0])
        def pieces(nodes):
            found=[];todo=set(nodes)
            while todo:
                seed=min(todo);reached={seed};stack=[seed]
                while stack:
                    for v in neighbors[stack.pop()]&todo:
                        if v not in reached:reached.add(v);stack.append(v)
                todo-=reached;found.append(reached)
            return found
        def route(cluster,target):
            previous={u:None for u in cluster};queue=sorted(cluster)
            for u in queue:
                if u==target:break
                for v in sorted(neighbors[u]&remaining):
                    if v not in previous:previous[v]=u;queue.append(v)
            path=set();node=target if target in previous else None
            while node is not None and node not in cluster:path.add(node);node=previous[node]
            return path
        def extract(order,obstructions,lift=False):
            cap=min(len(remaining)-1,64);tried=set();scratch=[]
            for u in order[:40]:
                if u==root:continue
                fixed=present.copy();fixed[list(units[u])]=False
                axes=[unit_vector(m.axis) for i in units[u] for j,a,b,m in partners[i] if fixed[j] and m.axis is not None and np.linalg.norm(m.axis)>1e-8]
                directions=[]
                for d in withdrawal_directions(units[u],fixed)+[s*x for x in axes for s in (1,-1)]+[np.array([0.,-1.,0.])]:
                    if not any(float(d@v)>.999 for v in directions):directions.append(d)
                directions.sort(key=lambda d:-float(d@up))
                if lift:directions=[d for d in directions if float(d@up)>.5]
                for direction in directions[:4]:
                    cluster={u}
                    for _ in range(32):
                        rest=remaining-cluster
                        if not rest:break
                        parts=pieces(rest)
                        if len(parts)>1:
                            # Fragments hanging only from the cluster travel with it.
                            keep=next((p for p in parts if root in p),None) if root is not None else None
                            keep=keep or max(parts,key=lambda p:(sum(len(units[v]) for v in p),-min(p)))
                            cluster=remaining-keep-set().union(*(p for p in parts if p is not keep and p<=ground))
                        if (root is not None and root in cluster) or len(cluster)>cap:break
                        key=(frozenset(cluster),dkey(direction))
                        if key in tried:break
                        tried.add(key)
                        moving=tuple(sorted(i for v in cluster for i in units[v]))
                        fixed=present.copy();fixed[list(moving)]=False
                        ok,j=clear(moving,direction,fixed,scratch)
                        if ok:
                            if build(moving):return tuple(sorted(cluster)),direction
                            break
                        if j is None or owner[j]==root:break
                        grown=route(cluster,owner[j])
                        if not grown:break
                        cluster|=grown
            return None
        while len(remaining)>1:
            cuts=articulation(remaining,neighbors)
            order=sorted(remaining,key=priority);obstructions=[];chosen=None
            # Builds go bottom-up: in reverse, take whatever lifts off upward
            # first, then what slides out sideways, and only then what can
            # only drop out downward (read forward: pushed in from below).
            for tier in (.5,-.5,'lift',None):
                if tier=='lift':
                    # Pieces at the top that lock each other come off upward
                    # together (read forward: a finished subbuild put on from
                    # above) rather than pulling the bottom out from under them.
                    if build is not None:chosen=extract(sorted(remaining,key=lambda u:-float(centers[u]@up)),obstructions,lift=True)
                else:
                    for u in order:
                        if u==root or (u in cuts and not strands_ok(u)):continue
                        direction=attempt(units[u],obstructions,tier)
                        if direction is not None:chosen=((u,),direction);break
                if chosen is not None:break
            if chosen is None and root in remaining and root not in cuts:
                direction=attempt(units[root],obstructions)
                if direction is not None:chosen=((root,),direction)
            if chosen is None and build is not None:chosen=extract(order,obstructions)
            if chosen is None:
                details=(' Observed obstructions: '+'; '.join(obstructions)) if obstructions else ' Removing a candidate would split the remaining assembly, or no usable boundary connector was found.'
                blocked.append(f'{scope}: no checked straight insertion sequence; hinge/clip flexibility, loops or manual repositioning may be needed.'+details);break
            members,direction=chosen;remaining-=set(members)
            for u in members:present[list(units[u])]=False
            reverse.append((members[0] if len(members)==1 else members,direction))
            last=(set(members),np.mean([centers[u] for u in members],axis=0))
            progress(f'Planning {scope}: {len(remaining)} units remain')
        if blocked:
            partials[tuple(units)]=(sorted(remaining),reverse.copy())
            return [],blocked
        first=next(iter(remaining)); return [(first,None)]+list(reversed(reverse)),[]
    base=base_of(range(len(refs)))
    if not joints and len(groups)>1:
        grouporder,issues=peel(groups,'assembly',root=next(k for k,g in enumerate(groups) if base in g))
    else:grouporder,issues=[(0,None)],[]
    # Failed predefined chunks are handled by the connected partition search
    # below, rather than replaying almost the same ordering for every chunk.
    planned_groups=[];failed_cores={};solved_cores={};solved_shapes={};congruence=Congruence(refs,lib)
    def connected(ids):
        if not ids:return False
        seen={min(ids)};pending=list(seen)
        while pending:
            for j in adjacency[pending.pop()] & ids:
                if j not in seen:seen.add(j);pending.append(j)
        return seen==ids
    def construct(group,depth=0):
        signature=tuple(sorted(group));offset=len(planned_groups)
        if signature in solved_cores:
            pages,cached_groups,gid=solved_cores[signature]
            planned_groups.extend(cached_groups)
            return [dict(s,group=s['group']+offset) for s in pages],[],gid+offset
        kind=congruence.kind(group) if 1<len(group)<=REPEAT_LIMIT else None
        for other in solved_shapes.get(kind,[]):
            # A rigid copy of an already planned subbuild reuses its plan:
            # its internal sweeps are the same motions carried by (R,t).
            found=congruence.match(other,group)
            if not found:continue
            mapping,R,_=found;pages,cached_groups,gid=solved_cores[other]
            carry=lambda ids:[mapping[i] for i in ids]
            planned_groups.extend([carry(g) for g in cached_groups])
            copied=[]
            for page in pages:
                page=dict(page,group=page['group']+offset,visible=carry(page['visible']),added=carry(page['added']))
                if page.get('direction') is not None:page['direction']=(R@np.asarray(page['direction'],dtype=float)).tolist()
                copied.append(page)
            solved_cores[signature]=([dict(s,group=s['group']-offset) for s in copied],planned_groups[offset:].copy(),gid)
            return copied,[],gid+offset
        pages,issues,gid=construct_uncached(group,depth)
        if not issues:
            solved_cores[signature]=([dict(s,group=s['group']-offset) for s in pages],planned_groups[offset:].copy(),gid-offset)
            if kind is not None:solved_shapes.setdefault(kind,[]).append(signature)
        return pages,issues,gid
    def buildable(parts,depth):
        if depth>=9:return False
        checkpoint=len(planned_groups)
        _,failed,_=construct(sorted(parts),depth+1)
        del planned_groups[checkpoint:]
        return not failed
    def assemble(group,order,depth,core=None):
        """Pages for a checked order; clusters become nested subbuilds."""
        checkpoint=len(planned_groups);children={}
        for item,withdraw in order:
            if isinstance(item,tuple):
                parts=sorted(group[u] for u in item)
                childpages,failed,cgid=construct(parts,depth+1)
                if failed:
                    del planned_groups[checkpoint:];return None,failed
                children[item]=(childpages,cgid,parts)
        planned_groups.append(group);gid=len(planned_groups)
        pages=list(core[0]) if core else [];built=list(core[1]) if core else []
        for item,withdraw in order:
            if isinstance(item,tuple):
                childpages,cgid,parts=children[item];pages+=childpages;built+=parts
                pages.append(dict(kind='join',group=cgid,visible=built.copy(),added=parts,
                    direction=(-withdraw).tolist(),staging_distance=staging(parts,withdraw)))
            else:
                added=[group[item]];built+=added
                pages.append(dict(kind='part',group=gid,visible=built.copy(),added=added,
                    direction=None if withdraw is None else (-withdraw).tolist(),
                    staging_distance=None if withdraw is None else staging(added,withdraw)))
        return pages,[]
    table_y=float(HI[:,1].max())
    def grounded(ids):
        # Pieces standing on the table (LDraw y points down): a base is
        # never lifted onto what it carries.
        return any(HI[i,1]>=table_y-2 for i in ids)
    def assemble_units(group,units,order,depth,labels=None):
        """Pages for a checked order of units, some of them whole sub-models.
        Units with the same label are the separate parts of one sub-model
        (a figure and its tail standing apart); following each other, they
        go on in one step, side by side."""
        checkpoint=len(planned_groups);children={}
        members=lambda item:sorted(i for u in (item if isinstance(item,tuple) else (item,)) for i in units[u])
        for item,withdraw in order:
            parts=members(item)
            if len(parts)>1:
                childpages,failed,cgid=construct(parts,depth+1)
                if failed:
                    del planned_groups[checkpoint:];return None,failed
                children[item]=(childpages,cgid,parts)
        planned_groups.append(group);gid=len(planned_groups);pages=[];built=[]
        label=lambda item:None if labels is None or isinstance(item,tuple) else labels[item]
        held=[]
        def release():
            # The parts of one sub-model go on together: each is built, then
            # one step puts them all in place.
            nonlocal held,built
            if not held:return
            if len(held)==1 or not built:
                for childpages,cgid,parts,withdraw,_ in held:
                    pages.extend(childpages)
                    if built:pages.append(dict(kind='join',group=cgid,visible=built+parts,added=parts,
                        direction=(-withdraw).tolist(),staging_distance=staging(parts,withdraw),submodel=grounded(built)))
                    built=built+parts
            else:
                for h in held:pages.extend(h[0])
                every=[i for h in held for i in h[2]]
                pages.append(dict(kind='join',group=held[-1][1],visible=built+every,added=every,
                    direction=(-held[0][3]).tolist(),staging_distance=staging(held[0][2],held[0][3]),submodel=True,
                    attachments=[dict(added=h[2],direction=(-h[3]).tolist(),staging_distance=staging(h[2],h[3])) for h in held]))
                built=built+every
            held=[]
        for item,withdraw in order:
            parts=members(item)
            if item in children and label(item) is not None and sum(1 for x in labels if x==label(item))>1 and withdraw is not None:
                if held and held[-1][4]!=label(item):release()
                held.append(children[item]+(withdraw,label(item)))
                continue
            release()
            if item in children:
                childpages,cgid,parts=children[item];pages+=childpages
                # Onto a smaller assembly off the table it is that one that goes
                # on the sub-model (add_small_to_large turns it round).
                if built:pages.append(dict(kind='join',group=cgid,visible=built+parts,added=parts,
                    direction=(-withdraw).tolist(),staging_distance=staging(parts,withdraw),submodel=grounded(built)))
                built+=parts
            else:
                built+=parts
                pages.append(dict(kind='part',group=gid,visible=built.copy(),added=parts,
                    direction=None if withdraw is None else (-withdraw).tolist(),
                    staging_distance=None if withdraw is None else staging(parts,withdraw)))
        release()
        return pages,[]
    def construct_uncached(group,depth=0):
        signature=tuple(sorted(group))
        if signature in failed_cores:return [],failed_cores[signature],None
        # The designer's sub-models (LDraw files inside the model) are its
        # subbuilds: each is finished first and then added to its parent in
        # one piece, whenever it can go on that way.
        if submodels is not None and len(group)>1:
            common=os.path.commonprefix([submodels[i] for i in group]);own=[];blocks={}
            for i in group:
                if len(submodels[i])>len(common):blocks.setdefault(submodels[i][len(common)],[]).append(i)
                else:own.append(i)
            # Parts of one sub-model that don't touch each other (a figure's
            # tail standing apart on the base) can't be put together in the
            # hand: each goes on where it holds, as a part of its own.
            split={}
            for name,members in blocks.items():
                left=set(members);k=0
                while left:
                    seen={min(left)};pending=list(seen)
                    while pending:
                        for j in adjacency[pending.pop()]&left:
                            if j not in seen:seen.add(j);pending.append(j)
                    split[(name,k)]=sorted(seen);left-=seen;k+=1
            blocks=split
            if blocks and len(own)+len(blocks)>1:
                units=[[i] for i in own]+[sorted(b) for b in blocks.values()];labels=[None]*len(own)+[key[0] for key in blocks]
                # A sub-model's own pieces are its main line; its children go on them.
                base=base_of(own or group);root=next(u for u,unit in enumerate(units) if base in unit)
                order,blocked=peel(units,f'sub-models of {common[-1] if common else "the model"}',root=root,build=lambda parts:buildable(parts,depth))
                if not blocked:
                    pages,failed=assemble_units(group,units,order,depth,labels)
                    if not failed:return pages,[],len(planned_groups)
        # Prefer completing articulated branches before adding them to the
        # parent. Cutting all hinge bearings together also handles paired axes.
        if depth<10 and len(group)>3:
            ids=set(group);joint_edges={pair for pair,ms in links.items() if any(m.type in ('hinge','ball','turntable','clip-bar','clip-edge') for m in ms)}
            unseen=ids.copy();branches=[]
            while unseen:
                found={min(unseen)};pending=list(found)
                while pending:
                    i=pending.pop()
                    for j in adjacency[i]&ids:
                        if tuple(sorted((i,j))) not in joint_edges and j not in found:found.add(j);pending.append(j)
                unseen-=found;branches.append(found)
            base=base_of(group)
            for a in sorted(branches,key=lambda s:(len(s),min(s))):
                b=ids-a
                if min(len(a),len(b))<2 or not connected(b):continue
                # The half holding the group's base is laid down first, the
                # other is completed and attached to it (a display stand is
                # built before the figures that stand on it).
                a,b=sorted(a),sorted(b);order,blocked=peel([a,b],f'completed articulated branch {len(a)} + {len(b)}',root=0 if base in a else 1)
                if blocked:continue
                checkpoint=len(planned_groups);pages=[];previous=[];ok=True
                for number,(unit,withdraw) in enumerate(order):
                    child=[a,b][unit];childpages,blocked,gid=construct(child,depth+1)
                    if blocked:ok=False;break
                    pages+=childpages
                    if number:pages.append(dict(kind='join',group=gid,visible=previous+child,added=child,direction=(-withdraw).tolist(),staging_distance=staging(child,withdraw),completed_branch=True))
                    previous+=child
                if ok:
                    planned_groups.append(group);return pages,[],len(planned_groups)
                del planned_groups[checkpoint:]
        root=group.index(base_of(group)) if len(group)>1 else None
        # A small subbuild (a callout) grows as one piece: each step holds
        # onto what is there, rather than two pieces lying side by side
        # until a later one bridges them.
        internal,issues=peel([[i] for i in group],f'subbuild ({len(group)} pieces)',root=root,build=lambda parts:buildable(parts,depth),tight=True) if 2<len(group)<=8 else ([],['loose'])
        if issues:internal,issues=peel([[i] for i in group],f'subbuild ({len(group)} pieces)',root=root,build=lambda parts:buildable(parts,depth)) if len(group)>1 else ([(0,None)],[])
        if not issues:
            pages,issues=assemble(group,internal,depth)
            if not issues:return pages,[],len(planned_groups)
        if depth>=10:return [],issues,None
        remaining,removed=partials.get(tuple((i,) for i in group),([],[]))
        if removed:
            # Keep already proven removals. Search only the trapped core rather
            # than repeatedly replanning hundreds of unobstructed outer parts.
            core=[group[u] for u in remaining]
            pages,failed,_=construct(core,depth+1)
            if not failed:
                pages,failed=assemble(group,list(reversed(removed)),depth,core=(pages,core))
            if failed:
                failed_cores[signature]=failed
                return [],failed,None
            return pages,[],len(planned_groups)
        # A stud-connected shell need not be one indivisible subbuild. Search
        # connected halves and small graph neighbourhoods, then actually verify
        # the completed halves can mate before recursively constructing them.
        ids=set(group);candidates={}
        def offer(a,priority=1):
            a=set(a);b=ids-a
            if min(len(a),len(b))<2 or not connected(a) or not connected(b):return
            a,b=sorted((a,b),key=lambda s:tuple(sorted(s)))
            key=tuple(sorted(a))
            crossing=sum(1 for i in a for j in adjacency[i]&b)
            value=(priority,crossing,abs(len(a)-len(b)),sorted(a),sorted(b))
            if key not in candidates or value[:3]<candidates[key][:3]:candidates[key]=value
        # A blocked pin/curved shell may need its actual obstructing neighbour
        # built with it, rather than an arbitrary spatial cut. Grow connected
        # obstacle closures, then test the resulting subassembly's real sweep.
        paths=list(blocked_by.items())
        seeds=[p for p in paths if len(p[0][0])<=8 and set(p[0][0])<=ids]
        for (moving,direction),_ in seeds[-96:]:
            local=set(moving)
            if not local or not local<=ids:continue
            for _ in range(8):
                obstacles={v[0] for (unit,d),v in paths if set(unit)<=local and d==direction and v[0] in ids-local}
                if not obstacles:break
                for target in sorted(obstacles):
                    queue=list(sorted(local));parent_path={i:None for i in local};found=False
                    for i in queue:
                        if i==target:found=True;break
                        for j in sorted(adjacency[i]&ids):
                            if j not in parent_path:parent_path[j]=i;queue.append(j)
                    if not found:continue
                    node=target
                    while node is not None and node not in local:
                        local.add(node);node=parent_path[node]
                offer(local,0)
                if len(local)>len(ids)//2:break
        # Articulated branches need not be separable by a world-axis plane.
        # Bridge subtrees are natural candidate limbs/subassemblies.
        entered={};low={};clock=[0]
        def bridges(i,parent=None):
            entered[i]=low[i]=clock[0];clock[0]+=1;subtree={i}
            for j in sorted(adjacency[i]&ids):
                if j==parent:continue
                if j in entered:low[i]=min(low[i],entered[j]);continue
                child=bridges(j,i);subtree|=child;low[i]=min(low[i],low[j])
                if low[j]>entered[i]:offer(child)
            return subtree
        bridges(min(ids))
        axes=[np.eye(3)[k] for k in range(3)]
        for i in group:
            for axis in refs[i].rot.T:
                if not any(abs(float(axis@v))>.999 for v in axes):axes.append(axis)
            if len(axes)>=9:break
        for axis in axes:
            values={i:float(refs[i].pos@axis) for i in group};levels=sorted(set(round(v,4) for v in values.values()))
            for lo,hi in zip(levels,levels[1:]):offer({i for i,v in values.items() if v<(lo+hi)/2})
        for seed in group:
            local={seed};front={seed}
            for _ in range(8):
                front=set().union(*(adjacency[i]&ids for i in front))-local if front else set()
                local|=front;offer(local)
                if len(local)>len(group)//2:break
        base=base_of(group)
        for _,_,_,a,b in sorted(candidates.values())[:96]:
            order,failed=peel([a,b],f'joining {len(a)} + {len(b)} pieces',root=0 if base in a else 1)
            if failed:continue
            checkpoint=len(planned_groups);pages=[];previous=[];ok=True
            for number,(unit,withdraw) in enumerate(order):
                child=[a,b][unit];part_pages,failed,gid=construct(child,depth+1)
                if failed:ok=False;break
                pages+=part_pages
                if number:pages.append(dict(kind='join',group=gid,visible=previous+child,added=child,
                    direction=(-withdraw).tolist(),staging_distance=staging(child,withdraw)))
                previous+=child
            if ok:
                planned_groups.append(group)
                return pages,[],len(planned_groups)
            del planned_groups[checkpoint:]
        failed_cores[signature]=issues
        return [],issues,None
    if issues or joints:
        pages,failed,_=construct(list(range(len(refs))))
        return pages,failed,planned_groups if not failed else groups
    steps=[]
    for sequence,(gi,direction) in enumerate(grouporder):
        group=groups[gi];pages,issues,gid=construct(group)
        if issues:return [],issues,groups
        steps+=pages
        if sequence:
            previous=[i for g,_ in grouporder[:sequence] for i in groups[g]]
            steps.append(dict(kind='join',group=gid,visible=previous+group,added=group,
                direction=(-direction).tolist(),staging_distance=staging(group,direction)))
    return steps,[],planned_groups


def configure_render(high_quality=False):
    import render
    render._cad_high_quality=high_quality
    path=os.environ.get('CAD_RAY_LIBRARY','')
    if not Path(path).is_file():return False
    dll=ctypes.CDLL(path)
    if not hasattr(dll,'cad_rasterize'):return False
    double=ctypes.POINTER(ctypes.c_double);integer=ctypes.POINTER(ctypes.c_longlong)
    dll.cad_rasterize.argtypes=[double,ctypes.c_int,ctypes.c_int,ctypes.c_int,double,integer]
    dll.cad_rasterize.restype=None
    def rasterize(triangles,width,height):
        triangles=np.ascontiguousarray(triangles,dtype=np.float64)
        depth=np.empty(width*height,dtype=np.float64);ids=np.empty(width*height,dtype=np.int64)
        dll.cad_rasterize(triangles.ctypes.data_as(double),len(triangles),width,height,depth.ctypes.data_as(double),ids.ctypes.data_as(integer))
        pixels=np.flatnonzero(ids>=0)
        return pixels,depth[pixels],ids[pixels]
    render.rasterize=rasterize
    return True


def finish_subbuilds_before_attachment(steps,groups,refs):
    """Move dependent additions earlier only after rechecking affected paths."""
    import physics
    from cad_contact_policy import refine_relation, curved_clip_matches
    steps=[dict(s,added=list(s['added']),visible=list(s['visible'])) for s in steps];groups=[list(g) for g in groups]
    bodies=[physics.Body(physics.get_shape(p.name),p.rot,p.pos) for p in refs];neighbors={i:set() for i in range(len(refs))}
    for i,a in enumerate(bodies):
        for j in range(i):
            b=bodies[j]
            if np.any(a.flo>b.fhi+1) or np.any(b.flo>a.fhi+1):continue
            if physics.snap_links(a,b)[0] or curved_clip_matches(a,b):neighbors[i].add(j);neighbors[j].add(i)
    def clear(step):
        direction=step.get('direction')
        if direction is None:return True
        fixed=set(step['visible'])-set(step['added'])
        for distance in np.arange(4,(step.get('staging_distance') or 8)+.001,4):
            for i in step['added']:
                a=bodies[i];moved=physics.Body(a.shape,a.R,a.t-np.array(direction)*distance)
                for j in fixed:
                    b=bodies[j]
                    if np.any(moved.flo>b.fhi+1) or np.any(b.flo>moved.fhi+1):continue
                    rel=refine_relation(moved,b,physics.relation(moved,b),physics.COLLIDE_MIN)
                    if rel and (rel.overlap>=physics.COLLIDE_MIN or any('not pressed home' not in c.reason for c in rel.conflicts)):return False
        return True
    index=0
    while index<len(steps):
        join=steps[index]
        if join['kind']!='join':index+=1;continue
        child=set(join['added']);pulled=[]
        for k in range(index+1,len(steps)):
            candidate=steps[k]
            if candidate['kind']!='part' or candidate.get('component')!=join.get('component'):continue
            additions=set(candidate['added']);existing=set(candidate['visible'])-additions;anchors=set().union(*(neighbors[i]&existing for i in additions))
            if anchors and anchors<=child:
                pulled.append(k);child|=additions
        if not pulled:index+=1;continue
        checkpoint=len(groups);gid=checkpoint+1;groups.append(sorted(child));built=set(join['added']);prefix=[];valid=True
        for k in pulled:
            s=dict(steps[k]);built|=set(s['added']);s.update(group=gid,visible=sorted(built),completed_before_attachment=True)
            prefix.append(s)
            if not clear(s):valid=False;break
        newjoin=dict(join,group=gid,added=sorted(child),visible=sorted(set(join['visible'])|child),completed_before_attachment=True)
        affected=[]
        if valid and clear(newjoin):
            for k in range(index+1,pulled[-1]+1):
                if k in pulled:continue
                s=dict(steps[k]);oldchild=set(join['added'])
                if oldchild&set(s['visible']):s['visible']=sorted(set(s['visible'])|child)
                if s['kind']=='join' and oldchild<=set(s['added']):s['added']=sorted(set(s['added'])|child)
                if not clear(s):valid=False;break
                affected.append(s)
        else:valid=False
        if valid:
            steps[index:pulled[-1]+1]=prefix+[newjoin]+affected
            index+=len(prefix)+1
        else:
            del groups[checkpoint:];index+=1
    return steps,groups


def collapse_single_piece_subbuilds(steps,groups):
    steps=[dict(s) for s in steps];groups=[list(g) for g in groups];removed=set()
    for k,s in enumerate(steps):
        if s['kind']!='join' or len(s['added'])!=1:continue
        piece=s['added'][0]
        for j in range(k-1,-1,-1):
            before=steps[j]
            if before['kind']=='part' and before['added']==[piece] and before['visible']==[piece]:
                removed.add(j);groups.append(list(s['visible']));s.update(kind='part',group=len(groups),single_piece_attachment=True);break
    return [s for k,s in enumerate(steps) if k not in removed],groups


def merge_repeated_steps(steps,refs):
    """Repeat similar independent attachments in one numbered operation."""
    import physics
    result=[];bodies={}
    def body(i):
        if i not in bodies:
            p=refs[i];bodies[i]=physics.Body(physics.get_shape(p.name),p.rot,p.pos)
        return bodies[i]
    for number,original in enumerate(steps,1):
        step=dict(original);step['source_steps']=[number];previous=result[-1] if result else None
        eligible=previous is not None and step['kind']==previous['kind']=='part' and step['group']==previous['group'] and step.get('component')==previous.get('component') and len(step['added'])==1 and len(previous['added'])<8 and step.get('direction') is not None and previous.get('direction') is not None
        if eligible:
            i=step['added'][0];p=refs[i];first=refs[previous['added'][0]]
            eligible=p.name==first.name and p.color==first.color and float(np.dot(step['direction'],previous['direction']))>.9999 and abs(float(p.rot[:,1]@first.rot[:,1]))>.9999 and all(np.linalg.norm(p.pos-refs[j].pos)<=80 and abs(float(np.dot(p.pos-refs[j].pos,step['direction'])))<=4 and not physics.snap_links(body(i),body(j))[0] for j in previous['added'])
        if eligible:
            # Preserve the proven one-at-a-time order; no simultaneous sweep is
            # claimed, and directly stacked/connected additions never merge.
            # Copies merge only when they sit at one depth along the way in
            # (one layer), so a repeat never hides pieces behind each other.
            previous['added']=previous['added']+step['added'];previous['visible']=list(step['visible']);previous['source_steps']+=step['source_steps'];previous['repeat_operation']=True
            previous['staging_distance']=min(previous.get('staging_distance') or 30,step.get('staging_distance') or 30)
        else:result.append(step)
    return result


def merge_into_layers(steps,refs,limit=5,reach=100.):
    """Put a few consecutive pieces in one step, the way printed
    instructions do: same subbuild, pushed in the same way, close together,
    none resting on another piece of the same step, and every one still goes
    in with all the others already in place, so they fit in any order."""
    import physics
    from cad_contact_policy import refine_relation, curved_clip_matches
    bodies={}
    def body(i):
        if i not in bodies:
            p=refs[i];bodies[i]=physics.Body(physics.get_shape(p.name),p.rot,p.pos)
        return bodies[i]
    def near(a,b):return not (np.any(a.flo>b.fhi+1) or np.any(b.flo>a.fhi+1))
    def near_box(i,j,gap=24.):
        a,b=body(i),body(j);return not (np.any(a.flo>b.fhi+gap) or np.any(b.flo>a.fhi+gap))
    def joined(i,j):
        a,b=body(i),body(j)
        return near(a,b) and bool(physics.snap_links(a,b)[0] or curved_clip_matches(a,b))
    def free(i,direction,distance,others):
        a=body(i)
        for shift in np.arange(4,distance+.001,4):
            moved=physics.Body(a.shape,a.R,a.t-np.asarray(direction)*shift)
            for j in others:
                b=body(j)
                if not near(moved,b):continue
                rel=refine_relation(moved,b,physics.relation(moved,b),physics.COLLIDE_MIN)
                if rel and (rel.overlap>=physics.COLLIDE_MIN or any('not pressed home' not in c.reason for c in rel.conflicts)):return False
        return True
    ups={}
    def up_for(step):
        """The way the studs of most pieces in this step's build point."""
        if step['group'] not in ups:
            votes={}
            for i in step['visible']:
                u=tuple(np.round(refs[i].rot@np.array([0.,-1.,0.]),2));votes[u]=votes.get(u,0)+1
            ups[step['group']]=np.array(max(votes,key=votes.get)) if votes else np.array([0.,-1.,0.])
        return ups[step['group']]
    def spots(ids):
        """How many separate places pieces ids go: pieces touching or
        nearly touching are one place."""
        left=set(ids);count=0
        while left:
            count+=1;todo=[left.pop()]
            while todo:
                i=todo.pop();close=[j for j in left if near_box(i,j,12.)]
                left-=set(close);todo+=close
        return count
    def move_of(step,i):
        for ids,d in step.get('moves') or []:
            if i in ids:return d
        return step.get('direction')
    def fits_with(cur,step):
        """Could step's pieces go into cur, judged on their own?"""
        if not (step['kind']==cur['kind']=='part' and step['group']==cur['group'] and step.get('component')==cur.get('component')):return False
        if step.get('direction') is None:return False
        if step.get('single_piece_attachment') or cur.get('single_piece_attachment'):return False
        if len(cur['added'])+len(step['added'])>limit:return False
        down=float(np.dot(step['direction'],up_for(step)))<-.9
        if cur.get('direction') is None:
            # A build's first step shows its first few pieces already put
            # together, as printed first steps do; so a piece that goes in
            # from below there needs no turn of the model.
            if len(step['added'])>2 or len(cur['added'])+len(step['added'])>(4 if down else 3):return False
        elif float(np.dot(step['direction'],cur['direction']))<=.999:
            # Printed steps often put in a piece from the side next to ones
            # pressed down, each with its own arrow; from below would need
            # the model turned over, and two ways in is the most a step shows.
            ways=[d for _,d in cur.get('moves') or [(None,cur['direction'])]]
            if any(float(np.dot(d,up_for(step)))>.3 for d in ways+[step['direction']]):return False
            if not any(float(np.dot(step['direction'],d))>.999 for d in ways) and len(ways)>=2:return False
        lots={(refs[i].name,refs[i].color) for i in cur['added']+step['added']}
        centre=np.mean([refs[i].pos for i in cur['added']],axis=0)
        # Three kinds of piece at most: more, and the reader has to sort out
        # which piece goes where from one picture.
        if len(lots)>3:return False
        # Close by, or touching the edge of what this step already lays: a
        # row of plates along a frame is one step however long it gets.
        # Pieces put in from the side are gathered only in one spot: a step
        # with arrows at several places sends the reader searching.
        sideways=not down or any(float(np.dot(d,up_for(step)))>-.9 for _,d in (cur.get('moves') or [(None,cur['direction'])]) if d is not None)
        # Pieces pushed in level from the side each get an arrow, so they
        # are gathered only where they touch: at most two places a step.
        level=any(abs(float(np.dot(d,up_for(step))))<.5 for _,d in (cur.get('moves') or [(None,cur['direction'])])+[(None,step['direction'])] if d is not None)
        if any(np.linalg.norm(refs[i].pos-centre)>(50. if sideways else reach) and not any(near_box(i,j,12. if level else 24.) for j in cur['added']) for i in step['added']):return False
        if level and spots(cur['added']+step['added'])>2:return False
        under={j for j in cur['added'] if any(joined(i,j) for i in step['added'])}
        # A small stack (a brick on the plate just placed, a tile on a side
        # stud) reads fine in one step, since the page shows it built up
        # in a callout; anything bigger is shown piece by piece.
        if under and cur.get('direction') is not None and len(cur['added'])+len(step['added'])>(3 if down else 2):return False
        if under and any(move_of(cur,j) is not None and float(np.dot(move_of(cur,j),step['direction']))<=.999 for j in under):return False
        if cur.get('direction') is None:return True
        return all(free(j,move_of(cur,j),max(8.,cur.get('staging_distance') or 8.),step['added']) for j in cur['added'] if j not in under)
    pending=[dict(s) for s in steps];result=[]
    while pending:
        cur=pending.pop(0);result.append(cur)
        if cur['kind']!='part':continue
        # Look a few steps ahead: a later piece that sits on the same layer
        # joins this step, provided nothing in between holds it up or is
        # kept from going in by it.
        k=0;between=[]
        while k<len(pending) and k<8 and len(cur['added'])<limit:
            step=pending[k]
            if step['group']!=cur['group'] or step['kind']!='part':break
            ok=fits_with(cur,step)
            if ok and between:
                ok=(not any(joined(i,j) for i in step['added'] for b in between for j in b['added'])
                    and all(b.get('direction') is None or free(j,move_of(b,j),max(8.,b.get('staging_distance') or 8.),step['added']) for b in between for j in b['added']))
            if ok:
                pending.pop(k)
                if cur.get('direction') is not None and (cur.get('moves') or float(np.dot(step['direction'],cur['direction']))<=.999):
                    moves=cur.get('moves') or [[list(cur['added']),[float(x) for x in cur['direction']]]]
                    same=[m for m in moves if float(np.dot(m[1],step['direction']))>.999]
                    if same:same[0][0]=same[0][0]+list(step['added'])
                    else:moves.append([list(step['added']),[float(x) for x in step['direction']]])
                    cur['moves']=moves
                cur['added']=cur['added']+step['added']
                if cur.get('direction') is None:
                    cur['direction']=step['direction'] if float(np.dot(step['direction'],up_for(step)))<-.9 else [float(x) for x in -up_for(step)]
                for b in [cur]+between:b['visible']=list(dict.fromkeys(list(b['visible'])+step['added']))
                cur['source_steps']=cur.get('source_steps',[])+step.get('source_steps',[])
                cur['staging_distance']=min(cur.get('staging_distance') or 30,step.get('staging_distance') or 30)
            else:
                between.append(step);k+=1
    return order_round_the_model(result,refs,body,near_box,joined,free,up_for,move_of)


def order_round_the_model(steps,refs,body,near_box,joined,free,up_for,move_of):
    """Within a run of steps on one build, put the steps that need nothing
    from each other in an order that works round the model once: finish the
    side in view before going to the far side, rather than turning the model
    back and forth for every layer. A step stays after any step it rests on
    or whose way in it would block."""
    def plain(s):return s['kind']=='part' and s.get('direction') is not None and not s.get('copies') and not s.get('single_piece_attachment')
    out=list(steps);n=0
    while n<len(out):
        if not plain(out[n]):n+=1;continue
        m=n
        while m+1<len(out) and plain(out[m+1]) and out[m+1]['group']==out[n]['group'] and out[m+1].get('component')==out[n].get('component'):m+=1
        run=out[n:m+1]
        placed_before=[i for i in run[0]['visible'] if i not in set(run[0]['added'])]
        if len(run)>=4 and set(run[-1]['visible'])==set(placed_before)|{i for s in run for i in s['added']}:
            up=up_for(run[-1]);ids=list(run[-1]['visible'])
            where=np.array([refs[i].pos for i in ids],float)
            e1=np.cross(up,[0.,0.,1.] if abs(up[2])<.9 else [1.,0.,0.]);e1/=np.linalg.norm(e1);e2=np.cross(up,e1)
            def outward(i):
                """Which way piece i faces out of the part of the build round it."""
                d=where-np.asarray(refs[i].pos,float);height=d@up;flat=d-np.outer(height,up)
                close=(np.linalg.norm(flat,axis=1)<60.)&(np.abs(height)<40.)
                v=-flat[close].mean(axis=0) if close.any() else np.zeros(3)
                return v/(np.linalg.norm(v) or 1.)
            def angle(s):
                """Which side of the build a step works on, round the up axis;
                None when it works on top or on several sides at once."""
                v=np.mean([outward(i) for i in s['added']],axis=0)
                if np.linalg.norm(v)<.4:return None
                return math.atan2(float(v@e2),float(v@e1))
            def apart(a,b):
                if a is None or b is None:return 0.
                d=abs(a-b)%(2*math.pi);return min(d,2*math.pi-d)
            cache={}
            def after(b,a):
                """Must step a come before step b?"""
                key=(id(a),id(b))
                if key not in cache:
                    need=False
                    for i in b['added']:
                        for j in a['added']:
                            if near_box(i,j,40.) and joined(i,j):need=True;break
                        if need:break
                    if not need:
                        for j in a['added']:
                            reach=max(8.,a.get('staging_distance') or 8.)
                            others=[i for i in b['added'] if near_box(i,j,reach+8.)]
                            if others and not free(j,move_of(a,j),reach,others):need=True;break
                    cache[key]=need
                return cache[key]
            angles={id(s):angle(s) for s in run}
            # The side being worked on stays where it started, not where the
            # last step happened to be: drifting a little with every step
            # walks the work round the model and back again.
            order=[run[0]];left=run[1:];side=angles[id(run[0])]
            while left:
                ready=[s for k,s in enumerate(left) if not any(after(s,a) for a in left[:k])]
                pick=ready[0]
                if side is not None:
                    near=[s for s in ready if apart(angles[id(s)],side)<=math.pi/3]
                    if near:pick=near[0]
                    else:pick=min(ready,key=lambda s:apart(angles[id(s)],side));side=angles[id(pick)]
                elif angles[id(pick)] is not None:side=angles[id(pick)]
                order.append(pick);left.remove(pick)
            if any(a is not b for a,b in zip(order,run)):
                out[n:m+1]=[dict(s,visible=list(placed_before)+[i for x in order[:k+1] for i in x['added']]) for k,s in enumerate(order)]
        n=m+1
    return out


def share_repeated_subbuilds(steps,refs,lib):
    """Show a subbuild that is built two or more times once, with ×N.

    A block is the run of steps that builds one subbuild before its join (or
    one independent component). Rigidly congruent blocks become one block
    with copies=N; their joins stay in order and merge into one operation
    when the copies attach one after another at matching or mirrored places."""
    steps=[dict(s) for s in steps];congruence=Congruence(refs,lib);blocks=[]
    for k,s in enumerate(steps):
        if s['kind']!='join':continue
        child=set(s['added']);start=k;made=set()
        while start>0 and made!=child and set(steps[start-1]['added'])<=child and set(steps[start-1]['visible'])<=child:
            start-=1;made|=set(steps[start]['added'])
        if made==child and 1<len(child)<=REPEAT_LIMIT:blocks.append((start,k,sorted(child),k))
    components={}
    for k,s in enumerate(steps):
        if s.get('component') is not None:components.setdefault(s['component'],[]).append(k)
    if len(components)>1:
        for ks in components.values():
            parts=sorted({i for k in ks for i in steps[k]['added']})
            if ks==list(range(ks[0],ks[-1]+1)) and 1<len(parts)<=REPEAT_LIMIT:blocks.append((ks[0],ks[-1]+1,parts,None))
    removed=set();classes=[]
    for start,end,parts,join in sorted(blocks,key=lambda b:(-(b[1]-b[0]),b[0])):
        if any(k in removed for k in range(start,end)):continue
        for cls in classes:
            if not any(k in range(cls['start'],cls['end']) for k in range(start,end)) and congruence.match(cls['parts'],parts):
                removed.update(range(start,end));cls['copies'].append((parts,join));break
        else:classes.append(dict(start=start,end=end,parts=parts,copies=[(parts,join)]))
    copies=[1]*len(steps);joins={}
    for number,cls in enumerate(classes):
        n=len(cls['copies'])
        if n<2:continue
        for k in range(cls['start'],cls['end']):copies[k]*=n
        for copy,(parts,join) in enumerate(cls['copies'],1):
            if join is not None:joins[join]=(number,copy,n)
    result=[]
    for k,s in enumerate(steps):
        if k in removed:continue
        if copies[k]>1:s['copies']=copies[k]
        if k in joins:
            number,copy,n=joins[k];s.update(repeat_class=number,copy=copy,of=n)
            s['attachments']=[dict(added=list(s['added']),direction=s.get('direction'),staging_distance=s.get('staging_distance'))]
            previous=result[-1] if result else None
            if previous is not None and previous.get('repeat_class')==number and len(previous['attachments'])<8 and similar_places(previous,s,refs):
                previous['attachments']+=s['attachments'];previous['added']=previous['added']+s['added']
                previous['visible']=list(s['visible']);previous['copy_range']=[previous.get('copy',1),copy]
                continue
        result.append(s)
    return result


def similar_places(first,second,refs):
    """Two attachments are alike when their insertion directions agree
    within about 30° (a fan of fingers), or are mirror images across the
    plane between the two copies (left and right)."""
    a,b=first['attachments'][0]['direction'],second['attachments'][0]['direction']
    if a is None or b is None:return a is None and b is None
    a,b=np.asarray(a,dtype=float),np.asarray(b,dtype=float)
    if float(a@b)>.85:return True
    ca=np.mean([refs[i].pos for i in first['attachments'][0]['added']],axis=0);cb=np.mean([refs[i].pos for i in second['attachments'][0]['added']],axis=0)
    n=cb-ca
    if np.linalg.norm(n)<1e-6:return False
    n=n/np.linalg.norm(n);mirrored=a-2*(a@n)*n
    return float(mirrored@b)>.85


# Elements sold already put together: (bottom half, top half). Builders get
# them as one piece, so the book places them as one.
FACTORY_PAIRS={('3680','3679')}


def factory_pairs(refs):
    """(bottom, top) piece ids of factory-assembled pairs in the model."""
    key=lambda r:r.name.lower().removesuffix('.dat')
    out=[];used=set()
    for a,r in enumerate(refs):
        for b,t in enumerate(refs):
            if a in used or b in used or a==b or (key(r),key(t)) not in FACTORY_PAIRS:continue
            if np.linalg.norm(np.asarray(r.pos,float)-np.asarray(t.pos,float))<2.:
                out.append((a,b));used|={a,b}
    return out


def keep_pairs_together(steps,pairs):
    """Add both halves of a factory pair in the step that adds the first."""
    steps=[dict(s) for s in steps]
    for a,b in pairs:
        at=lambda i:next((k for k,s in enumerate(steps) if i in s['added']),None)
        ka,kb=at(a),at(b)
        if ka is None or kb is None or ka==kb:continue
        e,l=min(ka,kb),max(ka,kb);first,late=(a,b) if ka<kb else (b,a)
        if steps[l]['kind']!='part' or steps[e]['kind']!='part' or steps[l].get('copies') or steps[e].get('copies'):continue
        steps[e]['added']=list(steps[e]['added'])+[late];steps[e]['visible']=list(steps[e]['visible'])+[late]
        for k in range(e+1,l):
            if first in steps[k]['visible'] and late not in steps[k]['visible']:steps[k]['visible']=list(steps[k]['visible'])+[late]
        rest=[i for i in steps[l]['added'] if i!=late]
        if rest:steps[l]['added']=rest
        else:steps.pop(l)
    return steps


def instructions(refs,lib,out,size,plan_only=False,paths=None):
    import render,ldraw,physics
    progress('Checking connectors and planning reverse assembly')
    warnings=[]
    links={}
    pairs=factory_pairs(refs)
    # The top half comes on the bottom half, so it belongs to that half's sub-model.
    if paths:
        paths=list(paths)
        for a,b in pairs:paths[b]=paths[a]
    steps,issues,groups=assembly_plan(refs,lib,warnings,links,paths)
    if not issues:
        steps,groups=finish_subbuilds_before_attachment(steps,groups,refs)
        steps,groups=collapse_single_piece_subbuilds(steps,groups)
        steps=merge_repeated_steps(steps,refs)
        steps=merge_into_layers(steps,refs)
        steps=share_repeated_subbuilds(steps,refs,lib)
        steps=add_small_to_large(steps,groups)
        steps=attach_when_built(steps)
        steps=area_by_area(steps,refs,links=links)
        # The designer's sub-models already say what is built together.
        if paths is None:steps=figure_by_figure(steps,refs,links)
        steps=keep_pairs_together(steps,pairs)
    (out/'plan.json').write_text(json.dumps(dict(steps=steps,issues=issues,warnings=warnings,groups=groups,
        final_pose_check_passed=bool(groups),assembly_path_found=not issues,
        checks='Full final-pose relation; 4 LDU sampled straight withdrawal/insertion. No continuous swept-volume, hand access, gravity/stability or flexible hinge-path proof.'),indent=2))
    if issues:
        stage='Final-pose legality check failed. ' if not groups else 'Final-pose geometry checks passed, but the planner could not establish a buildable sequence. '
        raise ValueError(stage+'; '.join(issues[:6])+' See plan.json. Nothing has been labelled verified.')
    if plan_only:return dict(steps=len(steps),groups=len(groups),warnings=warnings,plan='plan.json')
    return render_instructions(refs,lib,out,size,steps,groups,warnings)


def perspective_points(points,center,distance):
    """Pinhole projection; reciprocal depth interpolates correctly in z-buffer."""
    p=np.asarray(points,dtype=float)-center
    depth=distance+p[...,2]
    if np.any(depth<=0):raise ValueError('Instruction geometry crosses the perspective camera')
    out=p.copy();out[...,:2]*=(distance/depth)[...,None]
    out[...,2]=distance*(1-distance/depth)
    return out

def perspective_frame(points):
    lo,hi=points.min(0),points.max(0);center=(lo+hi)/2
    distance=max(float(np.linalg.norm(hi-lo)/2),1.)/np.tan(np.radians(20))
    return center,distance

class DisplayColors:
    """The library's colours as printed instructions show them: black and
    other very dark colours a little lighter and neutral, so their faces and
    edges still read against each other (the renderer keeps light edge lines
    on anything this dark)."""
    def __init__(self,colors):self._colors=colors;self._cache={}
    def __getattr__(self,name):return getattr(self._colors,name)
    def rgb(self,code):
        if code not in self._cache:
            rgb=np.array(self._colors.rgb(code),float);lum=.3*rgb[0]+.59*rgb[1]+.11*rgb[2]
            # As light as black can go and still keep the renderer's light
            # edge lines (drawn on anything under luminance 60).
            if code==0:rgb=np.array([59.,59.,61.])
            elif lum<52:rgb=np.clip(rgb+(52-lum)*.8,0,255)
            self._cache[code]=tuple(int(round(x)) for x in rgb)
        return self._cache[code]
_display_colors={}
def display_colors(colors):
    if id(colors) not in _display_colors:_display_colors[id(colors)]=DisplayColors(colors)
    return _display_colors[id(colors)]


def perspective_render(refs,*,size,lib,az=-40,el=30,fit_refs=None,**kwargs):
    # Adapt geometry into the existing tested raster/edge pipeline rather than
    # resampling a finished orthographic image. All geometry, lines and arrows
    # share the same pinhole camera and reciprocal depth.
    import render,ldraw
    from types import SimpleNamespace
    r,u,c=render.camera_basis(az,el);projection=np.stack([r,-u,-c])@ldraw.LDRAW_TO_BUILDER
    fitting=fit_refs if fit_refs is not None else refs
    points=np.concatenate([(lib.geom(p.name,'low').tris.reshape(-1,3)@p.rot.T+p.pos)@projection.T for p in fitting])
    center,distance=perspective_frame(points);geometries={}
    def converted(parts,prefix):
        result=[]
        for i,p in enumerate(parts):
            g=lib.geom(p.name,'low');name=f'{prefix}{i}'
            def warp(a):
                world=a@p.rot.T+p.pos
                return perspective_points(world@projection.T,center,distance)@projection
            tri=warp(g.tris);lines=warp(g.lines);cond=warp(g.cond)
            vertices=tri.reshape(-1,3)
            geometries[name]=SimpleNamespace(tris=tri,lines=lines,cond=cond,tcol=g.tcol,lcol=g.lcol,ccol=g.ccol,
                bbox=lambda exclude_studs=False,v=vertices:(v.min(0),v.max(0)))
            result.append(ldraw.Ref(name,p.color,np.zeros(3),np.eye(3),step=p.step))
        return result
    visible=converted(refs,'visible');fit=converted(fitting,'fit')
    proxy=SimpleNamespace(colors=display_colors(lib.colors),geom=lambda name,lod:geometries[name])
    image=render.render_refs(visible,size=size,lib=proxy,az=az,el=el,fit_refs=fit,**kwargs)
    image.info['cam'].update(perspective_center=center.tolist(),perspective_distance=distance,projection='perspective')
    return image

class InstructionViews:
    """Choose a stable view, changing it when the added assembly is occluded."""
    VIEWS=((-40,30),(40,30),(140,30),(-140,30),(-40,55),(40,55),(140,55),(-140,55),(-40,-30),(40,-30),(140,-30),(-140,-30))
    def __init__(self,refs,lib):
        self.refs=refs;self.lib=lib;self.world={};self.previous=(-40,30)

    def triangles(self,i):
        if i not in self.world:
            p=self.refs[i];self.world[i]=self.lib.geom(p.name,'low').tris@p.rot.T+p.pos
        return self.world[i]

    def scorer(self,visible,added,fit):
        """(fraction, pixels) of the added pieces left uncovered in a view."""
        import render,ldraw
        pieces=[self.triangles(i) for i in visible]
        triangles=np.concatenate(pieces);flags=np.concatenate([np.full(len(t),i in added) for i,t in zip(visible,pieces)])
        owner=np.concatenate([np.full(len(t),n) for n,t in enumerate(pieces)]) if pieces else np.zeros(0,dtype=np.int64)
        fitpoints=np.concatenate([self.triangles(i).reshape(-1,3) for i in fit])
        def score(view):
            r,u,c=render.camera_basis(*view);projection=np.stack([r,-u,-c])@ldraw.LDRAW_TO_BUILDER
            points=fitpoints@projection.T;origin,distance=perspective_frame(points);points=perspective_points(points,origin,distance)
            lo,hi=points.min(0),points.max(0);scale=224/max(float(hi[0]-lo[0]),float(hi[1]-lo[1]),1e-6);center=(lo+hi)/2
            t=perspective_points(triangles@projection.T,origin,distance);t[:,:,:2]=(t[:,:,:2]-center[:2])*scale+128
            pixels,depth,ids=render.rasterize(t,256,256)
            z=np.full(256*256,np.inf);np.minimum.at(z,pixels,depth)
            front=depth<=z[pixels]+1e-9;winners=np.full(256*256,-1,dtype=np.int64);winners[pixels[front]]=ids[front]
            shown=winners[winners>=0];seen=int(flags[shown].sum())
            alone,_,lone=render.rasterize(t[flags],256,256)
            fraction=seen/max(len(np.unique(alone)),1)
            # Every new piece has to show, not only most of them together:
            # a small piece hidden behind the others is one the reader
            # cannot find. Third value: the least-seen new piece's share.
            # Each new piece's own footprint, drawn alone: the rasterizer keeps
            # only the nearest surface, so drawn together a new piece wholly
            # behind another new one (a pin behind a cheek) would have none
            # and drop out of the count as if it were not there.
            total=np.zeros(len(pieces),dtype=np.int64)
            for q in np.unique(owner[flags]):total[q]=len(np.unique(render.rasterize(t[owner==q],256,256)[0]))
            got=np.bincount(owner[shown[flags[shown]]],minlength=len(pieces))
            have=total>0;worst=float((got[have]/total[have]).min()) if have.any() else 1.
            # Fourth: the pixels of the least-seen new piece, the one a
            # reader has to find.
            least=int(got[have].min()) if have.any() else 0
            # Fifth: which piece that is.
            who=visible[int(np.flatnonzero(have)[np.argmin(got[have])])] if have.any() else None
            return fraction,seen,worst,least,who
        return score

    def showcase(self,ids):
        """The view of a finished model that shows the most of its pieces:
        the front of a figure, where the face and details are, shows many
        more small pieces than its plain back."""
        import render,ldraw
        ids=list(ids);pieces=[self.triangles(i) for i in ids]
        triangles=np.concatenate(pieces);owner=np.concatenate([np.full(len(t),n) for n,t in enumerate(pieces)])
        def count(view):
            r,u,c=render.camera_basis(*view);projection=np.stack([r,-u,-c])@ldraw.LDRAW_TO_BUILDER
            points=triangles.reshape(-1,3)@projection.T;origin,distance=perspective_frame(points);points=perspective_points(points,origin,distance)
            lo,hi=points.min(0),points.max(0);scale=480/max(float(hi[0]-lo[0]),float(hi[1]-lo[1]),1e-6);center=(lo+hi)/2
            t=perspective_points(triangles@projection.T,origin,distance);t[:,:,:2]=(t[:,:,:2]-center[:2])*scale+256
            pixels,depth,tri=render.rasterize(t,512,512)
            z=np.full(512*512,np.inf);np.minimum.at(z,pixels,depth)
            front=depth<=z[pixels]+1e-9;winners=np.full(512*512,-1,dtype=np.int64);winners[pixels[front]]=owner[tri[front]]
            seen=np.bincount(winners[winners>=0],minlength=len(ids))
            return int((seen>=6).sum())
        return max(((a,30) for a in (-40,40,140,-140)),key=lambda v:(count(v),v==(-40,30)))

    def clearance(self,visible,moving,fit,back=None,seat=()):
        """Share of the moving pieces' outline drawn over open paper rather
        than over the rest of the model: a subbuild drawn on its way in reads
        only where it does not lie across other parts of the model. With
        back (the way to its place), also the share of the path there, which
        the arrow follows, that does not cross other parts (the seat aside)."""
        import render,ldraw
        rest=[i for i in visible if i not in moving];moving=[i for i in visible if i in moving]
        if not rest or not moving:return lambda view:1.
        A=np.concatenate([self.triangles(i) for i in moving]);B=np.concatenate([self.triangles(i) for i in rest])
        others=[i for i in rest if i not in set(seat)]
        C=np.concatenate([self.triangles(i) for i in others]) if others and back is not None else None
        if C is not None:
            middle=A.reshape(-1,3).mean(0);back=np.asarray(back,float)
            path=np.array([middle+back*t for t in np.linspace(.15,.8,14)])
        fitpoints=np.concatenate([self.triangles(i).reshape(-1,3) for i in fit])
        def clear(view):
            r,u,c=render.camera_basis(*view);projection=np.stack([r,-u,-c])@ldraw.LDRAW_TO_BUILDER
            points=fitpoints@projection.T;origin,distance=perspective_frame(points);points=perspective_points(points,origin,distance)
            lo,hi=points.min(0),points.max(0);scale=224/max(float(hi[0]-lo[0]),float(hi[1]-lo[1]),1e-6);center=(lo+hi)/2
            def silhouette(T):
                t=perspective_points(T@projection.T,origin,distance);t[:,:,:2]=(t[:,:,:2]-center[:2])*scale+128
                return np.unique(render.rasterize(t,256,256)[0])
            a=silhouette(A);share=1.-len(np.intersect1d(a,silhouette(B)))/max(len(a),1)
            if C is None:return share
            q=perspective_points((path@projection.T)[None],origin,distance)[0];q[:,:2]=(q[:,:2]-center[:2])*scale+128
            x=np.clip(np.round(q[:,0]).astype(int),0,255);y=np.clip(np.round(q[:,1]).astype(int),0,255)
            crossed=np.isin(y*256+x,silhouette(C))&~np.isin(y*256+x,a)
            return min(share,1.-float(crossed.mean()))
        return clear

    def score_without(self,view,visible,added,fit):
        return self.scorer(visible,added,fit)(view)[0]

    def choose(self,visible,added,fit):
        score=self.scorer(visible,added,fit)
        # Keep the camera still while the new pieces can still be seen well
        # enough: a reader turning the model every step loses their place.
        initial=score(self.previous) if self.previous in self.VIEWS else (0,0)
        if initial[0]>=.55 and initial[1]>=12:
            # ...except that a view from below is left as soon as a view
            # from above shows the new pieces well again.
            if self.previous[1]>0:return self.previous,False,initial[0]
            above=[(score(v),v) for v in self.VIEWS if v[1]>0]
            above=[(r,v) for r,v in above if r[0]>=.55 and r[1]>=12]
            if not above:return self.previous,False,initial[0]
            def turn(v):return abs((v[0]-self.previous[0]+180)%360-180)
            r,view=min(above,key=lambda x:(turn(x[1]),-x[0][0]))
            self.previous=view;return view,True,r[0]
        # Otherwise make the smallest turn that shows them: among the views
        # that show the new pieces nearly as well as the best one, take the
        # one closest to the current view, and look from below only when
        # nothing else works. Keep visible depth on every page: no
        # front/side/top orthographic views.
        ranked={v:score(v) for v in self.VIEWS}
        top=max(r[0] for r in ranked.values())
        def jump(v):
            p=self.previous
            yaw=abs((v[0]-p[0]+180)%360-180)/80
            return yaw+abs(v[1]-p[1])/25+(1.5 if v[1]<0 else 0)
        good=[v for v,r in ranked.items() if r[1]>=12 and r[0]>=max(.5,.85*top)] or [max(ranked,key=lambda v:(round(ranked[v][0],2),ranked[v][1]))]
        view=min(good,key=lambda v:(jump(v),-ranked[v][0]));changed=view!=self.previous;self.previous=view
        return view,changed,ranked[view][0]

    def occluders(self,view,visible,added,fit,minimum=3):
        """Pieces in front of the added pieces in this view, most covering first."""
        import render,ldraw
        visible=list(visible);pieces=[self.triangles(i) for i in visible]
        triangles=np.concatenate(pieces);owners=np.concatenate([np.full(len(t),i) for i,t in zip(visible,pieces)])
        flags=np.isin(owners,list(added))
        fitpoints=np.concatenate([self.triangles(i).reshape(-1,3) for i in fit])
        r,u,c=render.camera_basis(*view);projection=np.stack([r,-u,-c])@ldraw.LDRAW_TO_BUILDER
        points=fitpoints@projection.T;origin,distance=perspective_frame(points);points=perspective_points(points,origin,distance)
        lo,hi=points.min(0),points.max(0);scale=224/max(float(hi[0]-lo[0]),float(hi[1]-lo[1]),1e-6);center=(lo+hi)/2
        t=perspective_points(triangles@projection.T,origin,distance);t[:,:,:2]=(t[:,:,:2]-center[:2])*scale+128
        pixels,depth,ids=render.rasterize(t,256,256)
        z=np.full(256*256,np.inf);np.minimum.at(z,pixels,depth)
        front=depth<=z[pixels]+1e-9;winners=np.full(256*256,-1,dtype=np.int64);winners[pixels[front]]=ids[front]
        where,_,_=render.rasterize(t[flags],256,256);where=np.unique(where)
        hidden=winners[where];hidden=hidden[(hidden>=0)]
        hidden=owners[hidden][~flags[hidden]]
        names,counts=np.unique(hidden,return_counts=True)
        return [int(i) for i,n in sorted(zip(names,counts),key=lambda x:-x[1]) if n>=minimum]


def flat_frame(refs,members,previous=None):
    """The turn that lays an assembly flat for building: as many pieces as
    possible square to the axes, then as many as possible studs up, then as
    close as possible to how it stands in the model. A previous frame is kept
    while it squares up nearly as many pieces, so the camera does not swing
    every time a subbuild grows."""
    rots=[refs[i].rot for i in members]
    def square(M):return bool(np.all(np.minimum(np.abs(M),np.abs(np.abs(M)-1))<2e-3))
    def score(F):
        turned=[F@R for R in rots]
        return sum(square(M) for M in turned),sum(float(M[1,1])>.999 for M in turned)
    candidates=[np.eye(3)];seen=set()
    for R in sorted(rots,key=lambda R:tuple(np.round(R,3).ravel())):
        k=tuple(np.round(R,3).ravel())
        if k in seen:continue
        seen.add(k);candidates.append(R.T)
    candidates.sort(key=lambda F:-sum(np.allclose(F@R,np.round(F@R),atol=2e-3) for R in rots))
    candidates=candidates[:24]
    yaws=[np.array([[c,0.,s],[0.,1.,0.],[-s,0.,c]]) for c,s in ((1,0),(0,1),(-1,0),(0,-1))]
    best=max(((score(F),float(np.trace(Q@F)),Q@F) for F in candidates for Q in yaws),key=lambda x:(x[0],x[1]))
    if previous is not None:
        kept=score(previous)
        if kept[0]>=.9*best[0][0] and kept[1]>=.9*best[0][1]:return previous
    return best[2]


def framing(refs,lib,steps,assemblies,minimum=80.,growth=2.):
    """Pieces each step's camera is fitted to.

    Within one assembly the zoom is held steady and only steps out when the
    build has grown to about twice the size it had when that zoom was set, so
    a first small piece is not a speck in a frame sized for the finished
    subbuild and the camera does not creep on every page."""
    bounds={}
    def extent(ids):
        lo=np.full(3,np.inf);hi=np.full(3,-np.inf)
        for i in ids:
            if i not in bounds:
                p=refs[i];v=lib.geom(p.name,'low').tris.reshape(-1,3)@p.rot.T+p.pos
                bounds[i]=(v.min(0),v.max(0)) if len(v) else (p.pos,p.pos)
            lo=np.minimum(lo,bounds[i][0]);hi=np.maximum(hi,bounds[i][1])
        return max(float(np.linalg.norm(hi-lo)),minimum)
    def box_of(ids):
        extent(ids);return np.min([bounds[i][0] for i in ids],axis=0),np.max([bounds[i][1] for i in ids],axis=0)
    fits=[None]*len(steps);k=0
    while k<len(steps):
        run=k
        while run+1<len(steps) and assemblies[run+1] is assemblies[k]:run+=1
        start=k
        while start<=run:
            limit=growth*extent(steps[start]['visible']);end=start
            while end<run and extent(steps[end+1]['visible'])<=limit:end+=1
            shown=sorted(set(steps[end]['visible'])&assemblies[start] or steps[end]['visible'])
            for t in range(start,end+1):fits[t]=shown
            # Work in one corner of a big model for a few steps is shown
            # close up, held still while the work stays there.
            whole=extent(shown);t=start
            # Small subbuilds go on in a callout, as part of the work.
            small=lambda s:s['kind']=='part' or len(s['added'])<7 or bool(s.get('attachments')) and max(len(a['added']) for a in s['attachments'])<7
            while t<=end:
                # A big subbuild going on is framed on its own, further down;
                # the small work after it starts a stretch of its own.
                if not small(steps[t]):t+=1;continue
                u=t;lo,hi=box_of(steps[t]['added'])
                while u<end and small(steps[u+1]):
                    nlo,nhi=box_of(steps[u+1]['added'])
                    if float(np.linalg.norm(np.maximum(hi,nhi)-np.minimum(lo,nlo)))>.5*whole:break
                    lo,hi=np.minimum(lo,nlo),np.maximum(hi,nhi);u+=1
                size=max(float(np.linalg.norm(hi-lo)),minimum)
                # A lone small subbuild going onto a far bigger model is shown
                # nearer too, or its spot is a speck on the whole model.
                lone=all(steps[x]['kind']=='join' for x in range(t,u+1)) and whole>3*size
                # Only for a stretch of four steps or more: each zoom in and
                # out reads to the reader as the model being moved, so a
                # short close-up costs more than it shows.
                # And only on a model big enough that its studs are drawn
                # small (whole model fitted, a stud under about 30 px of a
                # 1024 px page); a small figure fits the page readably.
                # A short stretch that ends the work on this model before a
                # new subbuild starts costs no zoom back out, so it counts too;
                # The book's last steps are followed by no more work at all.
                last=u==run and (run+1<len(steps) and u-t>=1 or run+1==len(steps))
                if small(steps[t]) and (u-t>=3 or lone or last) and whole>1.8*size and whole>300:
                    # Pieces lying within reach of the work, not the big
                    # plates under it, which would pull the whole model back
                    # into the picture.
                    # At most about 1.45 times closer than the whole model,
                    # so the reader still sees where on the model they are
                    # (closer crops read as a slab of studs with no landmark).
                    # The book's very last work may come closer: no step
                    # follows that would zoom back out.
                    cap=2.2 if u==run and run+1==len(steps) else 1.45
                    reach=max(.2*size,(whole/cap-size)/2);near=[]
                    for i in steps[u]['visible']:
                        a,b=box_of([i])
                        # On the last page the other figure standing right
                        # behind would fill the frame: pieces count by their
                        # middle there, and the rest is cut off at the edge.
                        if cap>1.45:
                            if np.all((a+b)/2>=lo-reach) and np.all((a+b)/2<=hi+reach):near.append(i)
                        elif np.all(a>=lo-reach) and np.all(b<=hi+reach):near.append(i)
                    for x in range(t,u+1):fits[x]=sorted(set(near)|set(steps[x]['added']))
                t=u+1
            start=end+1
        k=run+1
    # A subbuild attached to a much bigger model is shown close up: itself and
    # the part of the model around where it goes, as LEGO does, not as a
    # small thing on a model shrunk to fit the page.
    def box(ids):
        extent(ids);lo=np.min([bounds[i][0] for i in ids],axis=0);hi=np.max([bounds[i][1] for i in ids],axis=0);return lo,hi
    for t,step in enumerate(steps):
        # Small ones go on in a callout with the usual view of the model.
        # (Several small ones built in a callout, two arms, are small work.)
        if step['kind']!='join' or len(step['added'])<7:continue
        if step.get('attachments') and max(len(a['added']) for a in step['attachments'])<7:continue
        lo,hi=box(step['added']);reach=max(float(np.linalg.norm(hi-lo)),minimum)*.75
        if extent(step['visible'])<2.2*extent(step['added']):continue
        added=set(step['added'])
        # Pieces centred near the spot: a big neighbour reaching in (an arm
        # of the other figure) would pull its whole figure into the frame.
        def close(i):
            a,b=box([i]);c_=(a+b)/2;return bool(np.all(c_<=hi+reach) and np.all(c_>=lo-reach))
        fits[t]=sorted(i for i in step['visible'] if i in added or close(i))
    return fits


RED=(220,40,30);INK=(28,28,28);PAPER=(255,255,255);PARTS_BOX=(206,227,246);CALLOUT=(255,243,208)
# Pages that build a subbuild on its own get a faint tint, so the reader
# sees at a glance that this is a separate piece and not the main model.
SUBBUILD_PAPER=(243,246,250)
# A subbuild built inside another one gets a deeper tint, so the reader sees
# that this is a new, separate piece and not more of the one around it.
NESTED_PAPER=(228,236,247)
UP_VIEWS=((-40,30),(40,30),(140,30),(-140,30),(-40,55),(40,55),(140,55),(-140,55))
TURN_OVER=np.diag([1.,-1.,-1.])
FONT_FILES=('/System/Library/Fonts/Supplemental/Arial Bold.ttf','/Library/Fonts/Arial Bold.ttf',
    '/usr/share/fonts/truetype/dejavu/DejaVuSans-Bold.ttf','C:/Windows/Fonts/arialbd.ttf')
_fonts={}

def font(px):
    from PIL import ImageFont
    px=max(8,int(round(px)))
    if px not in _fonts:
        for name in FONT_FILES:
            try:_fonts[px]=ImageFont.truetype(name,px);break
            except OSError:continue
        else:_fonts[px]=ImageFont.load_default(px)
    return _fonts[px]

def text_box(text,px):
    if not text:return 0,0
    box=ImageDraw.Draw(Image.new('L',(1,1))).textbbox((0,0),text,font=font(px),anchor='lt')
    return box[2]-box[0],box[3]-box[1]


# A new piece showing fewer pixels than this (of a 256-pixel picture of
# the work area) gets a close-up box; the box shows this far around it.
ZOOM_PX=260
# ... or fewer than this when it is about as light as what surrounds it.
ZOOM_DIM_PX=560
ZOOM_REACH=36.
TINY_PX=40
ZOOM_SPREAD=.1


def turn_icon(side):
    """LEGO's 'turn the model' sign: a framed circle of two arrows."""
    k=4;big=side*k;img=Image.new('RGBA',(big,big),(0,0,0,0));d=ImageDraw.Draw(img)
    w=max(2,round(big/22))
    d.rounded_rectangle([w//2,w//2,big-1-w//2,big-1-w//2],radius=round(big/6),fill=PAPER+(255,),outline=INK+(255,),width=w)
    c=big/2;r=big*.27;stroke=max(3,round(big/11));head=big*.15
    for start in (205,25):
        end=start+120
        d.arc([c-r,c-r,c+r,c+r],start=start,end=end,fill=INK+(255,),width=stroke)
        a=np.radians(end);tip=np.array([c+r*np.cos(a),c+r*np.sin(a)])
        along=np.array([-np.sin(a),np.cos(a)]);out=np.array([np.cos(a),np.sin(a)])
        d.polygon([tuple(tip+along*head),tuple(tip+out*head*.8-along*head*.15),tuple(tip-out*head*.8-along*head*.15)],fill=INK+(255,))
    q=big*.085;d.rounded_rectangle([c-q,c-q,c+q,c+q],radius=round(q/3),fill=(140,140,140,255))
    return img.resize((side,side),Image.LANCZOS)


def part_image(name,color,lib,cache,px_per_ldu,smallest,largest,bg):
    """One loose piece as a parts box shows it: as it comes out of the bag,
    seen from the front left, at a scale shared by every piece so sizes
    compare, cropped to the piece."""
    import ldraw,render
    key=(name,color,round(px_per_ldu,4),round(smallest),round(largest),bg)
    if key in cache:return cache[key]
    r,u,c=render.camera_basis(-40,30);projection=np.stack([r,-u,-c])@ldraw.LDRAW_TO_BUILDER
    points=lib.geom(name,'low').tris.reshape(-1,3)@projection.T
    extent=float(max((points.max(0)-points.min(0))[:2])) if len(points) else 20.
    side=max(16,round(float(np.clip(extent*px_per_ldu,smallest,largest))/.9))
    image=perspective_render([ldraw.Ref(name,color,np.zeros(3),np.eye(3))],size=side,lib=lib,ssaa=2,highlight=False,bg=bg,margin=.05)
    ink=np.abs(np.asarray(image).astype(int)-np.array(bg)).max(axis=2)>4
    ys,xs=np.nonzero(ink)
    if len(xs):image=image.crop((int(xs.min()),int(ys.min()),int(xs.max())+1,int(ys.max())+1))
    cache[key]=image;return image


def parts_box(lots,lib,P,cache,limit=None):
    """The pieces a step needs, each drawn large on LEGO's light blue box with
    its own count under it."""
    pad=round(.02*P);gap=round(.026*P);label=round(.036*P);limit=round(limit or .6*P)
    cells=[(part_image(name,color,lib,cache,1.6*P/1024,.07*P,.24*P,PARTS_BOX),f'{qty}x' if qty>1 else '') for (name,color),qty in lots]
    rows=[[]];width=0
    for image,text in cells:
        w=max(image.width,text_box(text,label)[0])
        if rows[-1] and width+gap+w>limit-2*pad:rows.append([]);width=0
        rows[-1].append((image,text,w));width+=(gap if width else 0)+w
    def row_height(row):
        return max(i.height for i,_,_ in row)+(round(label*1.25) if any(t for _,t,_ in row) else 0)
    W=max(sum(w for _,_,w in row)+gap*(len(row)-1) for row in rows)+2*pad
    H=sum(row_height(row) for row in rows)+round(gap*.6)*(len(rows)-1)+2*pad
    box=Image.new('RGBA',(W,H),(0,0,0,0));d=ImageDraw.Draw(box)
    d.rounded_rectangle([0,0,W-1,H-1],radius=round(.022*P),fill=PARTS_BOX+(255,))
    y=pad
    for row in rows:
        tall=max(i.height for i,_,_ in row);x=pad
        for image,text,w in row:
            box.paste(image,(x,y+tall-image.height))
            if text:d.text((x,y+tall+round(label*.25)),text,font=font(label),fill=INK,anchor='lt')
            x+=w+gap
        y+=row_height(row)+round(gap*.6)
    return box


def callout_box(cells,copies,P,fill=None):
    """LEGO's cream box of numbered mini steps for a small assembly made on the side."""
    pad=round(.016*P);number=round(.04*P);line=max(2,round(P/320))
    w,h=cells[0].size;n=len(cells);extra=round(.055*P) if copies>1 else 0
    W=n*w+(n+1)*pad;H=h+2*pad+extra
    img=Image.new('RGBA',(W,H),(0,0,0,0));d=ImageDraw.Draw(img)
    d.rounded_rectangle([0,0,W-1,H-1],radius=round(.018*P),fill=(fill or CALLOUT)+(255,),outline=INK+(255,),width=line)
    for k,cell in enumerate(cells):
        x=pad+k*(w+pad);img.paste(cell,(x,pad))
        if n>1:d.text((x+round(pad*.4),pad),str(k+1),font=font(number),fill=INK,anchor='lt')
        if k:d.line([(x-pad/2,pad*1.5),(x-pad/2,H-pad*1.5-extra)],fill=INK,width=max(1,line-1))
    if copies>1:d.text((W-pad,H-round(pad*.7)),f'{copies}x',font=font(.055*P),fill=INK,anchor='rb')
    return img


def preview_box(img,P):
    """A framed thumbnail: where the subbuild about to be built goes."""
    pad=round(.008*P);w,h=img.size
    out=Image.new('RGBA',(w+2*pad,h+2*pad),(0,0,0,0));d=ImageDraw.Draw(out)
    d.rounded_rectangle([0,0,out.width-1,out.height-1],radius=round(.015*P),fill=PAPER+(255,),outline=INK+(255,),width=max(2,round(P/400)))
    out.paste(img,(pad,pad));return out


def badge(text,P):
    px=round(.06*P);w,h=text_box(text,px);pad=round(.014*P)
    img=Image.new('RGBA',(w+2*pad,h+2*pad),(0,0,0,0));d=ImageDraw.Draw(img)
    d.rounded_rectangle([0,0,img.width-1,img.height-1],radius=pad,fill=PAPER+(255,),outline=INK+(255,),width=max(2,round(P/320)))
    d.text((pad,pad),text,font=font(px),fill=INK,anchor='lt')
    return img


def draw_arrow(draw,start,end,P,color=RED,scale=1.):
    start=np.asarray(start,float);end=np.asarray(end,float);delta=end-start;length=float(np.linalg.norm(delta))
    if length<3:return False
    unit=delta/length;side=np.array([-unit[1],unit[0]]);head=max(10,P*.026*scale);half=head*.55
    if length<head*1.9:start=end-unit*head*1.9
    base=end-unit*head
    draw.line([tuple(start),tuple(base+unit*2)],fill=color,width=max(3,round(P*.0055*scale)))
    draw.polygon([tuple(end),tuple(base+side*half),tuple(base-side*half)],fill=color)
    return True


def image_pixel(cam,view,point,width):
    """Where a point (display coordinates) lands in a perspective_render image."""
    import render,ldraw
    r,u,c=render.camera_basis(*view);projection=np.stack([r,-u,-c])@ldraw.LDRAW_TO_BUILDER
    p=perspective_points(projection@np.asarray(point,float),np.array(cam['perspective_center']),cam['perspective_distance'])
    return (p[:2]-np.array(cam['center'])[:2])*cam['scale']+width/2


def piece_seams(selected,visible,added,ghosts,view,cam,size,lib):
    """Pixels on the border between two different new pieces as drawn in a
    perspective_render image (selected[n] is visible[n], display coordinates)."""
    import render,ldraw
    from PIL import ImageFilter
    hidden=set(ghosts or ());new=set(added)
    r,u,c=render.camera_basis(*view);projection=np.stack([r,-u,-c])@ldraw.LDRAW_TO_BUILDER
    center=np.array(cam['perspective_center']);distance=cam['perspective_distance'];middle=np.array(cam['center'])[:2]
    tris=[];owner=[]
    for n,i in enumerate(visible):
        if i in hidden:continue
        p=selected[n];t=lib.geom(p.name,'low').tris
        if not len(t):continue
        q=perspective_points((t.reshape(-1,3)@p.rot.T+p.pos)@projection.T,center,distance)
        q[:,:2]=(q[:,:2]-middle)*cam['scale']+size/2
        tris.append(q.reshape(-1,3,3));owner.append(np.full(len(q)//3,n if i in new else -2))
    if not tris:return np.zeros((size,size),bool)
    t=np.concatenate(tris);owner=np.concatenate(owner)
    pixels,depth,ids=render.rasterize(t,size,size)
    z=np.full(size*size,np.inf);np.minimum.at(z,pixels,depth);front=depth<=z[pixels]+1e-9
    win=np.full(size*size,-1,dtype=np.int64);win[pixels[front]]=owner[ids[front]];win=win.reshape(size,size)
    isnew=win>=0;seam=np.zeros((size,size),bool)
    down=(win[1:]!=win[:-1])&isnew[1:]&isnew[:-1];seam[1:]|=down
    side=(win[:,1:]!=win[:,:-1])&isnew[:,1:]&isnew[:,:-1];seam[:,1:]|=side
    width=2*max(1,round(size/700))+1
    return np.asarray(Image.fromarray(seam.astype(np.uint8)*255).filter(ImageFilter.MaxFilter(width)))>0


def fade_cut_edges(img,paper,width):
    """A close-up cuts the model off at the picture's edge; fade it out
    there so the panel shows a view into a bigger model, not a sawn-off
    one."""
    a=np.asarray(img.convert('RGB')).astype(np.float32);h,w=a.shape[:2];paper=np.array(paper,np.float32)
    model=np.abs(a-paper).max(axis=2)>8;width=max(1,min(width,h//4,w//4))
    # A whole model keeps a clear margin; anything near an edge was cut.
    band=max(3,width//3)
    ramp=np.linspace(0.,1.,width,dtype=np.float32);keep=np.ones((h,w),np.float32)
    if model[:band].any():keep[:width]*=ramp[:,None]
    if model[-band:].any():keep[-width:]*=ramp[::-1][:,None]
    if model[:,:band].any():keep[:,:width]*=ramp[None,:]
    if model[:,-band:].any():keep[:,-width:]*=ramp[::-1][None,:]
    if keep.min()==1.:return img
    a=a*keep[...,None]+paper*(1-keep[...,None])
    return Image.fromarray(a.round().astype(np.uint8))


def place_model(mask,P,blocked,margin,bleed=.3,soft=(),core=None,keep=None):
    """Largest scale (1 = a square render the size of the panel) and offset
    at which the model's pixels stay clear of the header, badges and
    callouts, nearest the middle of the panel.

    A close-up is already cut off where it meets the picture's edge; that
    side may run off the page too (by up to `bleed` of its size), as LEGO
    lets a close-up run off the page, rather than shrinking the whole
    picture to clear a callout.

    keep: the new pieces' pixels, which must stay on the page and clear of
    the faded band along a cut edge, or the reader can't see them."""
    G=128;cell=P/G;pad=G;occupied=np.zeros((G+2*pad,G+2*pad),bool);panel=np.zeros_like(occupied)
    panel[pad:pad+G,pad:pad+G]=True
    f=round(.09*G);clear=np.zeros_like(occupied);clear[pad+f:pad+G-f,pad+f:pad+G-f]=True
    kept=None if keep is None or not keep.any() else Image.fromarray(keep.astype(np.uint8)*255)
    # Soft rects (a callout) need only stay clear of the core of a cut
    # close-up: the work and what it sits on, not the cut-off context.
    if core is None:blocked=list(blocked)+list(soft);soft=()
    softly=np.zeros_like(occupied)
    for rects_,grid in ((blocked,occupied),(soft,softly)):
        for x0,y0,x1,y1 in rects_:
            grid[pad+max(0,int(y0/cell)):pad+max(0,int(np.ceil(y1/cell))),pad+max(0,int(x0/cell)):pad+max(0,int(np.ceil(x1/cell)))]=True
    if not mask.any():return 1.,0.,0.
    inner_core=lambda k,y0,y1,x0,x1:(np.asarray(Image.fromarray(core.astype(np.uint8)*255).resize((k,k),Image.BOX))>0)[y0:y1,x0:x1]
    source=Image.fromarray(mask.astype(np.uint8)*255);edge=round(margin/cell)
    b=max(2,mask.shape[0]//60)
    cut=(mask[:,:b].any(),mask[:,-b:].any(),mask[:b].any(),mask[-b:].any())
    for s in (1.,.95,.9,.85,.8,.75,.7,.65,.6,.55,.5,.45,.4):
        k=max(2,round(s*G));m=np.asarray(source.resize((k,k),Image.BOX))>0
        if not m.any():continue
        ys,xs=np.nonzero(m);x0,x1,y0,y1=xs.min(),xs.max()+1,ys.min(),ys.max()+1;inner=m[y0:y1,x0:x1]
        run=round(bleed*k)
        lo_x,hi_x=edge-x0-(run if cut[0] else 0),G-edge-x1+(run if cut[1] else 0)
        lo_y,hi_y=edge-y0-(run if cut[2] else 0),G-edge-y1+(run if cut[3] else 0)
        if lo_x>hi_x or lo_y>hi_y:continue
        options=[];total=inner.sum();cin=inner_core(k,y0,y1,x0,x1) if soft else None
        kin=(np.asarray(kept.resize((k,k),Image.BOX))>0)[y0:y1,x0:x1] if kept is not None else None
        for ox in sorted({int(round(v)) for v in np.linspace(lo_x,hi_x,9)}):
            for oy in sorted({int(round(v)) for v in np.linspace(lo_y,hi_y,9)}):
                Y,X=pad+oy+y0,pad+ox+x0
                if (occupied[Y:Y+y1-y0,X:X+x1-x0]&inner).any():continue
                if soft and (softly[Y:Y+y1-y0,X:X+x1-x0]&cin).any():continue
                if kin is not None and (kin&~clear[Y:Y+y1-y0,X:X+x1-x0]).any():continue
                off=1-(panel[Y:Y+y1-y0,X:X+x1-x0]&inner).sum()/total
                # Most of the picture stays on the page.
                if off>.2:continue
                options.append((off*G+abs(ox+(x0+x1)/2-G/2)+abs(oy+(y0+y1)/2-G/2),ox,oy))
        if options:
            _,ox,oy=min(options);return s,ox*cell,oy*cell
    if kept is not None:return place_model(mask,P,blocked,margin,bleed,soft,core)
    return .4,(P-.4*P)/2,(P-.4*P)/2


class Contacts:
    """Where two pieces touch, from their connectors, with a box test first."""
    def __init__(self,refs,lib):
        import physics
        from cad_contact_policy import curved_clip_matches
        self.refs=refs;self.lib=lib;self.physics=physics;self.curved=curved_clip_matches;self.bodies={};self.boxes={};self.found={}
    def box(self,i):
        if i not in self.boxes:
            p=self.refs[i];v=self.lib.geom(p.name,'low').tris.reshape(-1,3)@p.rot.T+p.pos
            self.boxes[i]=(v.min(0),v.max(0)) if len(v) else (p.pos,p.pos)
        return self.boxes[i]
    def near(self,i,j,gap=4.):
        (a0,a1),(b0,b1)=self.box(i),self.box(j)
        return not (np.any(a0>b1+gap) or np.any(b0>a1+gap))
    def body(self,i):
        if i not in self.bodies:
            p=self.refs[i];self.bodies[i]=self.physics.Body(self.physics.get_shape(p.name),p.rot,p.pos)
        return self.bodies[i]
    def points(self,i,j):
        if (i,j) not in self.found:
            if not self.near(i,j):self.found[i,j]=[]
            else:
                a,b=self.body(i),self.body(j)
                self.found[i,j]=[m.point for m in self.physics.snap_links(a,b)[0]]+[m.point for m in self.curved(a,b)]
        return self.found[i,j]
    def center(self,ids):
        boxes=[self.box(i) for i in ids]
        return (np.min([b[0] for b in boxes],axis=0)+np.max([b[1] for b in boxes],axis=0))/2
    def clusters(self,ids,gap=8.):
        """Pieces split into groups that sit together."""
        ids=list(ids);owner={i:i for i in ids}
        def root(i):
            while owner[i]!=i:i=owner[i]
            return i
        for a in range(len(ids)):
            for b in range(a+1,len(ids)):
                if self.near(ids[a],ids[b],gap):owner[root(ids[a])]=root(ids[b])
        result={}
        for i in ids:result.setdefault(root(i),[]).append(i)
        return list(result.values())


def add_small_to_large(steps,groups):
    """Printed instructions add the smaller part to the larger one. A join
    that brings a big subbuild onto a few pieces laid loose beforehand
    instead adds those pieces to the subbuild once it is done; a join onto a
    smaller assembly shows that smaller assembly going onto the big one."""
    out=[dict(s) for s in steps];sets=[set(g) for g in groups];k=0
    while k<len(out):
        s=out[k]
        # A designer's sub-model goes onto its parent as drawn, whatever the sizes.
        if s['kind']=='join' and s.get('direction') is not None and not s.get('attachments') and not s.get('submodel'):
            moving=set(s['added']);target=[i for i in s['visible'] if i not in moving]
            laid=[m for m in range(k) if out[m]['kind']=='part' and set(out[m]['added'])<=set(target)] if target and len(target)<=len(moving) else []
            # A few loose pieces go onto a subbuild at least as big as they are.
            if target and len(target)<=len(moving) and len(target)<=4 and sorted(i for m in laid for i in out[m]['added'])==sorted(target):
                out[k]=dict(kind='part',group=s['group'],visible=list(s['visible']),added=list(target),
                    direction=[-float(x) for x in s['direction']],staging_distance=s.get('staging_distance'),reversed_join=True)
                for m in reversed(laid):out.pop(m)
                k-=len(laid)
            # A big assembly lowered from above onto a sizeable one below stays
            # the one that moves: turning the join round would push the lower
            # assembly up from underneath and show the model upside down.
            elif target and 2*len(target)<=len(moving) and not (s['direction'][1]>.7 and len(target)>=8):
                holder=[g for g,members in enumerate(sets,1) if members==set(target)]
                s.update(added=list(target),direction=[-float(x) for x in s['direction']],reversed_join=True)
                if holder:s['group']=holder[0]
        k+=1
    return out


def attach_when_built(steps):
    """Move each subbuild's pages to just before the step that attaches it,
    so the reader puts it on as soon as it is made rather than keeping
    several loose assemblies on the table. A subbuild's steps show only its
    own pieces and nothing else shows them before the join, so the move
    never changes what any step shows; nested subbuilds come along in order."""
    out=list(steps)
    for s in [s for s in steps if s['kind']=='join']:
        j=next(i for i,x in enumerate(out) if x is s)
        moving=set(s['added'])
        block=[i for i in range(j) if set(out[i]['visible'])<=moving]
        if not block:continue
        inside=set(block)
        if any(set(out[i]['visible'])&moving for i in range(block[0],j) if i not in inside):continue
        out=[x for i,x in enumerate(out[:j]) if i not in inside]+[out[i] for i in block]+out[j:]
    return out


def area_by_area(steps,refs,near=40.,links=None):
    """Finish one area of a build before moving to the next, the way printed
    instructions do: within a stretch of steps on one build, a step (or a
    small subbuild with the step that attaches it) that needs nothing from
    the steps before it is brought forward to follow work in the same spot,
    so the reader is not sent from one end of the model to the other and
    back. A step stays after any step whose pieces it touches and after
    any step whose way in it would block."""
    import physics
    bodies={}
    def box(i):
        if i not in bodies:
            p=refs[i];b=physics.Body(physics.get_shape(p.name),p.rot,p.pos);bodies[i]=(np.asarray(b.flo,float),np.asarray(b.fhi,float))
        return bodies[i]
    def overlap(a,b,gap=1.):return not (np.any(a[0]>b[1]+gap) or np.any(b[0]>a[1]+gap))
    def ways(s):
        if s.get('moves'):return [(ids,d) for ids,d in s['moves']]
        return [(s['added'],s.get('direction'))]
    def swept(s):
        out=[]
        for ids,d in ways(s):
            if d is None:continue
            d=np.asarray(d,float);reach=max(24.,s.get('staging_distance') or 24.)
            for i in ids:
                lo,hi=box(i);back=(lo-d*reach,hi-d*reach);out.append((np.minimum(lo,back[0]),np.maximum(hi,back[1])))
        return out
    linked={tuple(sorted(k)) for k in links} if links else None
    def needs(a,b):
        """Must unit a stay before unit b?"""
        ja,jb=a[-1],b[-1]
        if linked is not None:
            # Known connections: a unit waits for what it snaps onto, and for
            # nothing it merely sits beside (a tile on a tower's side may wait
            # for the next course of the tower and go on with its own side).
            if any(tuple(sorted((i,j))) in linked or overlap(box(i),box(j),-1.) for i in ja['added'] for j in jb['added']):return True
            return any(overlap(w,box(j),-.5) for w in swept(ja) for j in jb['added'])
        if any(overlap(box(i),box(j)) for i in ja['added'] for j in jb['added']):return True
        return any(overlap(w,box(j),0.) for w in swept(ja) for j in jb['added'])
    def plain(s):return s['kind']=='part' and s.get('direction') is not None and not s.get('copies') and not s.get('single_piece_attachment')
    def small_join(s):return s['kind']=='join' and len(s['added'])<=6 and not s.get('attachments') and not s.get('copies') and not s.get('of')
    out=[];n=0
    while n<len(steps):
        s=steps[n]
        if not plain(s):out.append(s);n+=1;continue
        shown=[i for i in s['visible'] if i not in set(s['added'])]
        units=[];m=n
        while m<len(steps):
            x=steps[m]
            if plain(x) and set(x['visible'])==set(shown)|set(x['added']) and set(x['added']).isdisjoint(shown):
                units.append([x]);shown=list(x['visible']);m+=1;continue
            # A small subbuild built right here and attached to this build:
            # its own steps and the join move as one.
            j=m
            while j<len(steps) and j-m<6 and steps[j]['kind']=='part':j+=1
            j=next((q for q in range(m,min(j,len(steps)-1)+1) if steps[q]['kind']=='join'),None)
            if j is not None and not (small_join(steps[j]) and all(set(steps[q]['visible'])<=set(steps[j]['added']) for q in range(m,j))):j=None
            if j is not None and set(steps[j]['visible'])==set(shown)|set(steps[j]['added']) and set(steps[j]['added']).isdisjoint(shown):
                units.append(steps[m:j+1]);shown=list(steps[j]['visible']);m=j+1;continue
            break
        if len(units)<3:
            out+=[x for u in units for x in u];n=m;continue
        def spot(u):return np.array([refs[i].pos for i in u[-1]['added']],float)
        # Which side of the build a unit works on: the side in view is
        # finished before the model is turned, as in order_round_the_model;
        # nearness only orders the work within one side.
        where=np.array([refs[i].pos for i in units[-1][-1]['visible']],float);up=np.array([0.,-1.,0.])
        def side(u):
            v=np.zeros(3)
            for i in u[-1]['added']:
                d=where-np.asarray(refs[i].pos,float);h=d@up;flat=d-np.outer(h,up)
                close_=(np.linalg.norm(flat,axis=1)<60.)&(np.abs(h)<40.)
                w=-flat[close_].mean(axis=0) if close_.any() else np.zeros(3);v+=w/(np.linalg.norm(w) or 1.)
            v/=max(1,len(u[-1]['added']))
            return None if np.linalg.norm(v)<.4 else math.atan2(float(v[0]),float(-v[2]))
        def apart(a,b):
            if a is None or b is None:return 0.
            d=abs(a-b)%(2*math.pi);return min(d,2*math.pi-d)
        sides={id(u):side(u) for u in units}
        order=[units[0]];left=units[1:];facing=sides[id(units[0])]
        while left:
            ready=[u for k,u in enumerate(left) if not any(needs(a,u) for a in left[:k])]
            last=spot(order[-1])
            close=[u for u in ready if np.min(np.linalg.norm(spot(u)[:,None,:]-last[None,:,:],axis=2))<=near]
            same=lambda us:[u for u in us if apart(sides[id(u)],facing)<=math.pi/3]
            pick=(same(close) or same(ready) or close or ready)[0];order.append(pick);left.remove(pick)
            if sides[id(pick)] is not None and (facing is None or apart(sides[id(pick)],facing)>math.pi/3):facing=sides[id(pick)]
        base=[i for i in units[0][-1]['visible'] if i not in set(units[0][-1]['added'])]
        if units[0][-1]['kind']=='part':base=[i for i in units[0][0]['visible'] if i not in set(units[0][0]['added'])]
        shown=list(base)
        for u in order:
            last=u[-1];shown=shown+[i for i in last['added'] if i not in set(shown)]
            out+=u[:-1]+[dict(last,visible=list(shown))]
        n=m
    return out


def figure_by_figure(steps,refs,links,share=.3,least=20):
    """Build a scene one figure at a time, as printed booklets do (often one
    bag each): the base first, then everything of one figure (its body, the
    subbuilds attached to it) before the next figure. Planning bottom-up
    otherwise hops between figures standing side by side, a layer of each in
    turn. A figure is what stays joined by studs once the base's bottom
    layer is set aside, with pieces stacked above one another (a head on its
    body) counted together. Steps keep any order they need: a step stays
    after a step whose pieces it touches or whose way in it would block."""
    import physics
    n=len(refs)
    if n<40 or not steps:return steps
    boxes={}
    def box(i):
        if i not in boxes:
            p=refs[i];b=physics.Body(physics.get_shape(p.name),p.rot,p.pos);boxes[i]=(np.asarray(b.flo,float),np.asarray(b.fhi,float))
        return boxes[i]
    bottom=max(box(i)[1][1] for i in range(n))
    base={i for i in range(n) if box(i)[1][1]>=bottom-17}
    near={i:set() for i in range(n)}
    for a,b in links:near[a].add(b);near[b].add(a)
    seen=set();comps=[]
    for s0 in range(n):
        if s0 in base or s0 in seen:continue
        todo=[s0];c=[];seen.add(s0)
        while todo:
            a=todo.pop();c.append(a)
            for b in near[a]:
                if b not in base and b not in seen:seen.add(b);todo.append(b)
        comps.append(c)
    # Pieces above one another belong together even where the planner's
    # links miss the joint: merge parts whose footprints mostly overlap.
    def foot(c):
        lo=np.min([box(i)[0] for i in c],axis=0);hi=np.max([box(i)[1] for i in c],axis=0);return lo,hi
    parent=list(range(len(comps)))
    def root(k):
        while parent[k]!=k:parent[k]=parent[parent[k]];k=parent[k]
        return k
    feet=[foot(c) for c in comps]
    for a in range(len(comps)):
        for b in range(a+1,len(comps)):
            (la,ha),(lb,hb)=feet[a],feet[b]
            # Only parts that meet in height: a head over its body, not a
            # rock far below an overhanging head.
            if max(la[1]-hb[1],lb[1]-ha[1])>8:continue
            la,ha,lb,hb=la[[0,2]],ha[[0,2]],lb[[0,2]],hb[[0,2]]
            w=np.maximum(0,np.minimum(ha,hb)-np.maximum(la,lb));area=lambda l,h:max(1.,float(np.prod(np.maximum(h-l,1))))
            if float(np.prod(w))>=share*min(area(la,ha),area(lb,hb)):parent[root(a)]=root(b)
    figure={i:'base' for i in base}
    sizes={}
    for k,c in enumerate(comps):sizes[root(k)]=sizes.get(root(k),0)+len(c)
    for k,c in enumerate(comps):
        for i in c:figure[i]=root(k) if sizes[root(k)]>=least else None
    if sum(1 for v in sizes.values() if v>=least)<2:return steps
    # The top build and which steps add to it directly.
    latest={};into={}
    for k,s in enumerate(steps):
        if s['kind']=='part':latest[s['group']]=set(s['visible']);continue
        rest=set(s['visible'])-set(s['added'])
        # A reversed join sets the bigger build onto the subbuild's group.
        g=next((g for g,v in latest.items() if v==rest),None)
        if g is None:return steps
        into[k]=g;latest[g]=set(s['visible'])
    main=into.get(len(steps)-1,steps[-1]['group'])
    flag=[(s['kind']=='part' and s['group']==main) or into.get(k)==main for k,s in enumerate(steps)]
    units=[];buf=[]
    for k,s in enumerate(steps):
        if s['kind']=='join' and (s.get('copy') or 1)>1 and units and not buf:units[-1].append(k);continue
        buf.append(k)
        if flag[k]:units.append(buf);buf=[]
    if buf:units.append(buf)
    if len(units)<3:return steps
    def added(u):return [i for k in units[u] if flag[k] for i in steps[k]['added']]
    def label(u):
        votes={}
        for i in added(u):
            f=figure.get(i)
            if f is not None:votes[f]=votes.get(f,0)+(.01 if f=='base' else 1)
        return max(votes,key=votes.get) if votes else None
    labels=[label(u) for u in range(len(units))]
    def ways(s):
        if s.get('moves'):return [(ids,d) for ids,d in s['moves']]
        return [(s['added'],s.get('direction'))]
    def swept(u):
        out=[]
        for k in units[u]:
            if not flag[k]:continue
            s=steps[k]
            for ids,d in ways(s):
                if d is None:continue
                d=np.asarray(d,float);reach=max(24.,s.get('staging_distance') or 24.)
                for i in ids:
                    lo,hi=box(i);out.append((np.minimum(lo,lo-d*reach),np.maximum(hi,hi-d*reach)))
        return out
    def lohi(ids):
        return np.array([box(i)[0] for i in ids]),np.array([box(i)[1] for i in ids])
    spans=[lohi(added(k)) if added(k) else None for k in range(len(units))]
    def hits(a,b_span,gap):
        if b_span is None:return False
        lo,hi=b_span
        return bool(np.any(np.all((a[0]<=hi+gap)&(lo<=a[1]+gap),axis=1)))
    # A unit must stay after one it sits on (stud links), after one whose
    # way in it would block, and, within one figure, after one it touches.
    before={}
    for b in range(len(units)):
        for a in range(b):
            if spans[a] is None or spans[b] is None:continue
            mine=set(added(b))
            if (any(near[i]&mine for i in added(a)) or any(hits(w,spans[b],0.) for w in swept(a))
                or (labels[a]==labels[b] and any(hits(box(i),spans[b],1.) for i in added(a)))):before.setdefault(b,set()).add(a)
    order=[];left=list(range(len(units)));current='base'
    while left:
        placed=set(order)
        ready=[k for k in left if before.get(k,set())<=placed]
        mine=[k for k in ready if labels[k]==current]
        if mine:pick=mine[0]
        elif any(labels[k]==current for k in left):
            # The figure waits on something else: loose bits or base work
            # first, else just what it needs from another figure.
            pick=next((k for k in ready if labels[k] in (None,'base')),ready[0])
        else:
            current=labels[ready[0]];pick=ready[0]
        order.append(pick);left.remove(pick)
    if order==sorted(order):return steps
    out=[];shown=None
    for u in order:
        for k in units[u]:
            s=steps[k]
            if not flag[k]:out.append(s);continue
            if shown is None:shown=[i for i in s['visible'] if i not in set(s['added'])]
            shown=shown+[i for i in s['added'] if i not in set(shown)]
            out.append(dict(s,visible=list(shown)))
    return out


def book_panels(steps,groups,refs=None):
    """Steps as the reader meets them. A small subbuild (up to six pieces in up
    to four steps) is folded into the step that attaches it, as a callout of
    mini steps, the way printed instructions box small side assemblies."""
    absorbed=set();minis={};by_class={}
    for j,s in enumerate(steps):
        if s['kind']!='join':continue
        # Its own part steps, even when another subbuild was built between
        # them and the join: the reader can make the small one when needed.
        g=s['group'];members=set(groups[g-1])
        inner=[t for t in range(j) if t not in absorbed and steps[t]['kind']=='part' and steps[t]['added']
            and set(steps[t]['added'])<=members and set(steps[t]['visible'])<=members]
        laid=sorted(i for t in inner for i in steps[t]['added'])
        if inner and len(members)<=6 and len(inner)<=4 and laid==sorted(members):
            minis[j]=[dict(visible=list(steps[t]['visible']),added=list(steps[t]['added']),direction=steps[t].get('direction')) for t in inner]
            absorbed.update(inner)
            if s.get('repeat_class') is not None:by_class.setdefault(s['repeat_class'],minis[j])
        elif not inner and s.get('repeat_class') in by_class:minis[j]=by_class[s['repeat_class']]
    panels=[dict(step=s,minis=minis.get(j)) for j,s in enumerate(steps) if j not in absorbed]
    if refs is None:return panels
    # The same small assembly attached twice in a row (a pair of legs) is
    # one step with a "2x" callout, as printed instructions show it.
    def lots(ids):return sorted((refs[i].name,refs[i].color) for i in ids)
    out=[]
    for p in panels:
        last=out[-1] if out else None;s=p['step']
        if (last and p['minis'] and last['minis'] and s['kind']=='join' and last['step']['kind']=='join' and len(s.get('attachments') or [1])==1
                and len(p['minis'])==len(last['minis']) and lots(s['added'])==lots(last['step']['added'])
                and set(last['step']['visible'])<=set(s['visible'])):
            first=last['step'];attachments=first.get('attachments') or [dict(added=list(first['added']),direction=first.get('direction'),staging_distance=first.get('staging_distance'))]
            if len(attachments)<4:
                merged=dict(s);merged['attachments']=attachments+(s.get('attachments') or [dict(added=list(s['added']),direction=s.get('direction'),staging_distance=s.get('staging_distance'))])
                merged['added']=[i for a in merged['attachments'] for i in a['added']]
                last['step']=merged;continue
        out.append(p)
    return out


def render_instructions(refs,lib,out,size,steps,groups,warnings):
    """Illustrate an already checked plan as LEGO-style step panels; legality
    remains the caller's gate."""
    import render,ldraw
    from PIL import ImageFilter
    ssaa=2 if getattr(render,'_cad_high_quality',False) else 1
    P=size;margin=round(.03*P);render.HIGHLIGHT_RGB=RED
    contacts=Contacts(refs,lib);part_cache={}
    group_sets=[set(g) for g in groups];everything=set(range(len(refs)))
    # Plan passes move a few pieces between builds without touching the
    # planner's groups: a build holds whatever its own part steps show.
    for st in steps:
        if st['kind']=='part' and 0<st['group']<=len(group_sets):group_sets[st['group']-1]|=set(st['visible'])
    main_builds={k for k,g in enumerate(group_sets) if not any(g<h for h in group_sets)}
    panels=book_panels(steps,groups,refs)
    def spread(view,frame,ids,among):
        # How much of the framed model's width the new pieces' spot spans:
        # a close-up only helps where it magnifies that spot a good deal.
        r,u,_=render.camera_basis(*view);M=np.stack([r,u])@ldraw.LDRAW_TO_BUILDER@np.asarray(frame,float)
        def width(ids):
            lo=np.min([contacts.box(i)[0] for i in ids],0);hi=np.max([contacts.box(i)[1] for i in ids],0)
            pts=np.array([[a,b,c] for a in (lo[0],hi[0]) for b in (lo[1],hi[1]) for c in (lo[2],hi[2])])@M.T
            return float(np.ptp(pts,0).max())
        return width(list(ids))/max(width(list(among)),1e-6)
    def lid_lift(step):
        """A piece laid over a much smaller support hides the studs it goes
        on and where on it they meet. Drawn lifted just clear of its spot,
        with an arrow, the support's studs show under it. Returns how far to
        lift it, or None when it is drawn in place."""
        added=list(step['added']);d=step.get('direction')
        if step['kind']!='part' or step.get('attachments') or step.get('moves') or d is None or not 1<=len(added)<=2:return None
        R=np.asarray(contacts.refs[added[0]].rot,float)
        def lb(i):
            p_=contacts.refs[i];t_=contacts.lib.geom(p_.name,'low').tris.reshape(-1,3)@p_.rot.T+p_.pos
            q_=t_@R if len(t_) else np.array([p_.pos@R]);return q_.min(0),q_.max(0)
        dl=np.asarray(d,float)@R;axis=int(np.argmax(np.abs(dl)))
        if abs(dl[axis])<.9:return None
        across=[a_ for a_ in range(3) if a_!=axis]
        seat=[j for j in step['visible'] if j not in set(added) and any(contacts.points(i,j) for i in added)]
        if not seat:return None
        A=[lb(i) for i in added];B=[lb(j) for j in seat]
        alo,ahi=np.min([x[0] for x in A],0),np.max([x[1] for x in A],0)
        blo,bhi=np.min([x[0] for x in B],0),np.max([x[1] for x in B],0)
        area=lambda lo,hi:float(np.prod([max(hi[a_]-lo[a_],0.) for a_ in across]))
        covered=all(blo[a_]>=alo[a_]-2 and bhi[a_]<=ahi[a_]+2 for a_ in across)
        if not covered or area(alo,ahi)<2.5*max(area(blo,bhi),1.):return None
        return float(ahi[axis]-alo[axis])+28.

    def covered_layers(step):
        """A step that presses a piece onto another new piece and covers it
        (a plate laid over bricks set in the same step) is two steps in a
        printed booklet: the covered piece first, where it shows, then what
        goes over it. Pieces of the step held only by other new pieces
        (a little stack put together in the hand) are left to a callout.
        Returns each piece's layer, or None when the step stays whole."""
        added=list(step['added']);d=step.get('direction')
        # A subbuild's first pieces are put down on the table.
        if d is None and len(step['visible'])==len(added):d=[0.,1.,0.]
        if step['kind']!='part' or step.get('attachments') or d is None or len(added)<2:return None
        # Measured along the pieces' own axes: a sub-model may sit at an
        # angle in the model (a tilted head), where world boxes say nothing.
        R=np.asarray(contacts.refs[added[0]].rot,float);spans={}
        def lbox(i):
            if i not in spans:
                p_=contacts.refs[i];t_=contacts.lib.geom(p_.name,'low').tris.reshape(-1,3)@p_.rot.T+p_.pos
                q_=t_@R if len(t_) else np.array([p_.pos@R]);spans[i]=(q_.min(0),q_.max(0))
            return spans[i]
        d=np.asarray(d,float)@R;axis=int(np.argmax(np.abs(d)))
        if abs(d[axis])<.9:return None
        across=[a for a in range(3) if a!=axis]
        before=[i for i in step['visible'] if i not in set(added)]
        # How deep each piece's outer face sits along the way in: a tall slope
        # on a plate has its middle level with the plate's, but its outer
        # face well out from it.
        depth={i:float(min(lbox(i)[0][axis]*d[axis],lbox(i)[1][axis]*d[axis])) for i in added};level={i:0 for i in added}
        def area(lo,hi):return float(np.prod(np.clip(hi[across]-lo[across],0,None)))
        changed=False
        # What all the step's pieces above it cover together: a 4x4 plate
        # under two 2x4 plates is hidden though neither covers most of it.
        together={}
        for j in added:
            jl,jh=lbox(j);own=area(jl,jh)
            if own>0:together[j]=sum(area(np.maximum(lbox(i)[0],jl),np.minimum(lbox(i)[1],jh))
                for i in added if depth[j]>depth[i]+4 and contacts.points(i,j))/own
        for i in sorted(added,key=lambda i:-depth[i]):
            under=[j for j in added if depth[j]>depth[i]+4 and contacts.points(i,j)]
            if not under:continue
            # Each piece it rests on must itself hold onto the model already
            # built (or onto a piece that does), so laid first it stays put.
            # (A subbuild's first pieces lie on the table.)
            if before and not all(level[j]>0 or any(contacts.points(j,b) for b in before) for j in under):continue
            lo,hi=lbox(i);hidden=False
            for j in under:
                jl,jh=lbox(j);own=area(jl,jh)
                # Pieces of one colour merge under one outline, so less
                # cover already hides that there are two.
                # A covered brick of another colour still shows its sides; a
                # covered plate or tile hardly shows at all.
                alike=contacts.refs[i].color==contacts.refs[j].color
                thin=float(jh[axis]-jl[axis])<=12
                share=area(np.maximum(lo,jl),np.minimum(hi,jh))/own if own>0 else 0.
                if share>0 and (alike or thin) and max(share,together.get(j,0.))>=(.3 if alike else .6):hidden=True
            if hidden:level[i]=max(level[j] for j in under)+1;changed=True
            else:level[i]=max(level[j] for j in under)
        return level if changed and len(set(level.values()))>1 else None
    def clump_layers(step,hidden=False):
        """Pieces of one step snapped onto each other (a brick and the plate
        on it, a tile on a new bracket) read as one shape under one outline,
        so the builder can't tell what goes where: laid one layer per step,
        each shows. Pieces side by side, not on each other, stay together.
        Returns each piece's layer, or None when the step stays whole."""
        added=list(step['added']);d=step.get('direction')
        if d is None and len(step['visible'])==len(added):d=[0.,1.,0.]
        if step['kind']!='part' or step.get('attachments') or d is None or len(added)<2:return None
        d=np.asarray(d,float);d/=max(np.linalg.norm(d),1e-9)
        before=[i for i in step['visible'] if i not in set(added)]
        depth={i:float(contacts.center([i])@d) for i in added};level={}
        # Pieces of clearly different colours on each other read apart (a
        # red brick on a white one); about as light, they merge into one.
        def alike(i,j):return float(np.linalg.norm(np.subtract(shades.rgb(refs[i].color),shades.rgb(refs[j].color),dtype=float)))<60
        for i in sorted(added,key=lambda i:-depth[i]):
            under=[j for j in level if depth[j]>depth[i]+4 and contacts.points(i,j)]
            level[i]=max((level[j]+(alike(i,j) or hidden) for j in under),default=0)
        if len(set(level.values()))<2:return None
        # Laid first, each layer must hold onto what is already built (or
        # lie on the table at a subbuild's start), else it would fall off.
        for i in added:
            lower=[j for j in added if level[j]<level[i]]
            if not (any(contacts.points(i,b) for b in before) or any(contacts.points(i,j) for j in lower) or not before and level[i]==0):return None
        return level
    def split_layers(step,level):
        """step as one step per layer of level, lowest first."""
        earlier=[i for i in step['visible'] if i not in set(step['added'])];shown=list(earlier);out=[]
        for lv in sorted(set(level.values())):
            ids=[i for i in step['added'] if level[i]==lv];shown=shown+ids
            part=dict(step,added=ids,visible=[i for i in step['visible'] if i in set(shown)])
            if step.get('moves'):
                moves=[[[i for i in m if i in set(ids)],w] for m,w in step['moves']];moves=[m for m in moves if m[0]]
                if len(moves)==1:part['direction']=moves[0][1];part.pop('moves')
                else:part['moves']=moves
            out.append(part)
        return out
    # The model itself is everything built onto the book's first piece,
    # whichever planner groups that passes through; only what is built
    # apart and attached later is a subbuild.
    first=panels[0]['step']['added'][0] if panels and panels[0]['step']['added'] else None
    main_line={k for k,g in enumerate(group_sets) if first in g}
    top=max(main_line,key=lambda k:len(group_sets[k])) if main_line else None
    main_builds|=main_line
    # A big sub-model going straight onto the model (a figure onto its
    # stand) is a chapter of its own: plain pages, like the model's.
    def parent_of(k):
        over=[h for h,g in enumerate(group_sets) if group_sets[k]<g]
        return min(over,key=lambda h:len(group_sets[h])) if over else None
    chapters={k for k,g in enumerate(group_sets) if k not in main_builds and len(g)>=.15*len(refs) and parent_of(k) in main_builds}
    # What a chapter starts from (a figure's body before its head goes on)
    # is the chapter itself.
    for c in list(chapters):
        firsts=[p_['step']['added'][0] for p_ in panels if p_['step']['added'] and set(p_['step']['added'])<=group_sets[c]]
        if firsts:chapters|={k for k,g in enumerate(group_sets) if k not in main_builds and firsts[0] in g and g<=group_sets[c]}
    # What the reader builds is followed through the pages rather than
    # taken from planner group ids: a part step goes on with the open build
    # whose pieces it still shows, a join closes the build that moves, and
    # each build is named by the smallest planner group holding all of it.
    # So a few first pieces the planner grouped apart are not a subbuild of
    # their own when the next steps simply build on them.
    builds=[];build_of={}
    for n,p in enumerate(panels):
        s=p['step'];shown=set(s['visible'])
        if s['kind']=='part':
            open_=[b for b in builds if b['open'] and b['pieces']<=shown]
            b=max(open_,key=lambda b:len(b['pieces'])) if open_ else None
            if b is None:b=dict(pieces=set(),open=True);builds.append(b)
            b['pieces']=shown;build_of[n]=b
        else:
            moving=set(s['added'])
            for b in builds:
                if b['open'] and b['pieces']<=moving:b['open']=False
    def named(b):
        holders=[k for k,g in enumerate(group_sets) if b['pieces']<=g]
        return min(holders,key=lambda k:len(group_sets[k])) if holders else None
    # Two builds can fall in the same planner group (a cap built apart and
    # set on the model the planner grouped with it). The one that is never
    # attached keeps the group; each other one is an assembly of its own,
    # so it gets its own view and frame and does not carry its turns over.
    by_name={};own={}
    for b in builds:by_name.setdefault(named(b),[]).append(b)
    for name,bs in by_name.items():
        if name is None or len(bs)<2:continue
        keep=max([b for b in bs if b['open']] or bs,key=lambda b:len(b['pieces']))
        for b in bs:
            if b is not keep:group_sets.append(set(b['pieces']));own[id(b)]=len(group_sets)-1
    def assembly(step,n=None):
        if step['kind']=='part':
            k=own.get(id(build_of[n]),named(build_of[n])) if n in build_of else step['group']-1
        else:
            # A join is shown on the assembly it completes.
            shown=set(step['visible']);holders=[k for k,g in enumerate(group_sets) if shown<=g]
            k=min(holders,key=lambda k:len(group_sets[k])) if holders else None
        return top if k in main_line else k
    keys=[assembly(p['step'],n) for n,p in enumerate(panels)]
    sets=[group_sets[k] if k is not None else everything for k in keys]
    fits=framing(refs,lib,[p['step'] for p in panels],sets)
    displays={}
    def display(frame):
        key=tuple(np.round(frame,3).ravel())
        if key not in displays:
            shown=[ldraw.Ref(p.name,p.color,frame@p.pos,frame@p.rot) for p in refs]
            displays[key]=(shown,InstructionViews(shown,lib))
        return displays[key]
    def turns(before,after):
        # The reader turns the model when it goes round or over, not when
        # the picture only looks down on it a little more steeply.
        return before is not None and (before[0]!=after[0] or abs((before[1][0]-after[1][0]+180)%360-180)>1)
    def pushes(frame,moves):
        up=down=0
        for d in moves:
            if d is None:continue
            d=frame@np.asarray(d,float);up+=float(d[1])<-.7;down+=float(d[1])>.7
        return 1 if up>=2 and up>down else 0
    base={};state={};previous_frame=None
    scored={}
    def score_at(m,frame,c):
        """(fraction, pixels) of panel m's new pieces left uncovered when its
        assembly is shown in frame, turned over or not (c[0]), from view c[1]."""
        # Keyed by what the page holds too, not just its place in the book:
        # a page whose pieces changed (a step split in two) is scored anew.
        s=panels[m]['step'];sig=(tuple(sorted(s['added'])),len(s['visible']),tuple(np.round(frame,3).ravel()))
        key=(m,c,sig)
        if key not in scored:
            sk=(m,c[0],'scorer',sig)
            if sk not in scored:
                frames=(frame,TURN_OVER@frame)
                scored[sk]=display(frames[c[0]])[1].scorer(s['visible'],set(s['added']),list(fits[m]))
            # A close work-area camera can sit inside far geometry; such a
            # view simply does not show the step.
            try:scored[key]=scored[sk](c[1])
            except ValueError:scored[key]=(0.,0,0.)
        return scored[key]
    def readable(x):return x[0]>=.4 and x[1]>=20 and x[2]>=.1
    showcase=InstructionViews(refs,lib).showcase(range(len(refs)))
    def choose(n,k,frame,prefer,window=12):
        """Keep the reader's view of this assembly while the new pieces show.
        When they stop showing, pick the view that will serve the most of the
        coming steps, so the model is turned once rather than back and forth,
        and turn it over (rather than look from below) only for pieces that
        go in from underneath."""
        frames=(frame,TURN_OVER@frame)
        # The model itself is shown from its front (the cover's view);
        # subbuilds from the usual corner.
        home=showcase if k is None or k in main_builds else (-40,30)
        previous=state.get(k);reference=previous or (prefer,home)
        # The last step shows the finished model like the cover does, when
        # its new pieces show well from there; the finished model is drawn
        # from the front after the steps anyway.
        if (n==len(panels)-1 and readable(score_at(n,frame,(0,home))) and score_at(n,frame,(0,home))[2]>=.5
                and score_at(n,frame,(0,home))[1]>=.5*max(score_at(n,frame,(0,v))[1] for v in UP_VIEWS)):
            state[k]=(0,home);return (0,home),turns(previous,(0,home)),score_at(n,frame,(0,home))[0],frames[0]
        ahead=[n]
        while len(ahead)<window and ahead[-1]+1<len(panels) and keys[ahead[-1]+1]==k:ahead.append(ahead[-1]+1)
        def run(c):
            count=0
            for m in ahead:
                if not readable(score_at(m,frame,c)):break
                count+=1
            return count
        span=ahead[:6]
        def seen(c):return sum(score_at(m,frame,c)[1] for m in span)
        def below(m):
            d=panels[m]['step'].get('direction')
            return panels[m]['step']['kind']=='part' and d is not None and float((frame@np.asarray(d,float))[1])<-.7
        # The model itself goes back to its front once that serves the next
        # few steps, rather than staying round the back for the rest of the
        # book; but not while the coming work shows far larger from where
        # the model is now (the rule below would only turn it back again).
        main=k is None or k in main_builds;front=(0,home)
        if main and previous is not None and previous!=front and run(front)>=min(3,len(ahead)) and 2.2*seen(front)>seen(previous):chosen=front
        # Pieces pressed in from underneath for this step and the next are
        # put on with the model turned over, as printed instructions do,
        # not pushed up into a plate seen from above.
        elif (previous is not None and reference[0]==0 and len(ahead)>=2 and all(below(m) for m in ahead[:2])
                and any(run(c)>=2 for c in [(1,v) for v in UP_VIEWS])):
            chosen=max([(1,v) for v in UP_VIEWS],key=lambda c:(min(run(c),len(ahead)),seen(c)))
        # The red outline finds a piece that is partly hidden; turning the
        # model costs the reader more than a half-covered new piece.
        elif previous is not None and readable(score_at(n,frame,reference)):
            chosen=reference
            # Work that moves to a face this view sees only at a slant (a
            # face built up over several steps) is worth one turn when
            # another view shows the coming pieces much larger.
            if len(span)>=3:
                base=max(seen(reference),1)
                better=[(reference[0],v) for v in UP_VIEWS if v!=reference[1]]
                # Lowering the eye over the same corner is not a turn for the
                # reader (no turn sign, same faces in view), so it is worth it
                # for less: a side face built up under a high view is seen
                # nearly edge on. Raising it again takes the full margin, or
                # flat work would bob the eye up and down.
                better=[c for c in better if run(c)>=len(span) and seen(c)>=(1.3 if c[1][0]==reference[1][0] and c[1][1]<reference[1][1] else 2.2)*base]
                if better:chosen=max(better,key=seen)
            # A piece pushed in sideways under a high view is seen on a
            # slant, its face nearly edge on: lower the eye over the same
            # corner (no turn for the reader) when that shows it better.
            d=panels[n]['step'].get('direction')
            if chosen==reference and d is not None and abs(float((frame@np.asarray(d,float))[1]))<.3 and reference[1][1]>30:
                low=(reference[0],(reference[1][0],30))
                if low[1] in UP_VIEWS and readable(score_at(n,frame,low)) and score_at(n,frame,low)[1]>=1.15*score_at(n,frame,reference)[1]:chosen=low
        # A new piece hidden for this one step only (the next one shows
        # again) is cut free in the picture instead: two turns for one step
        # cost the reader more.
        elif previous is not None and score_at(n,frame,reference)[0]>=.3 and len(ahead)>1 and all(readable(score_at(m,frame,reference)) for m in ahead[1:3]):
            chosen=reference
        else:
            upward=any(d is not None and float((frame@np.asarray(d,float))[1])<-.7
                for m in ahead for d in [panels[m]['step'].get('direction')] if panels[m]['step']['kind']=='part')
            candidates=[(o,v) for o in (0,1) for v in UP_VIEWS if o==reference[0] or o==0 or upward]
            def cost(c):
                return abs((c[1][0]-reference[1][0]+180)%360-180)/80+abs(c[1][1]-reference[1][1])/25
            def merit(c):
                # Turning the model over is a bigger change for the reader
                # than walking round it: it must earn two more steps. The
                # model's front wins a tie.
                return (run(c)-(2 if c[0]!=reference[0] else 0),main and c==front,-cost(c),score_at(n,frame,c)[0])
            chosen=max(candidates,key=merit)
            if previous is not None and run(chosen)<2<=len(ahead) and score_at(n,frame,reference)[0]>=.3:chosen=reference
            elif run(chosen)==0:
                chosen=max(candidates,key=lambda c:(round((score_at(n,frame,c)[0]+score_at(n,frame,c)[2])/2,2),-cost(c)))
        state[k]=chosen
        return chosen,turns(previous,chosen),score_at(n,frame,chosen)[0],frames[chosen[0]]
    def pull(shown,ids,way,distance):
        out=list(shown)
        for i in ids:p=shown[i];out[i]=ldraw.Ref(p.name,p.color,p.pos-way*distance,p.rot)
        return out
    single_colour={}
    def earlier_tint(selected,keep=.68):
        """Pieces from earlier steps a little lighter, so the new ones stand
        out where they sit among pieces of their own colour. Printed or
        multi-coloured pieces keep their own colours."""
        colours=display_colors(lib.colors);out={}
        for n,r in enumerate(selected):
            if r.step:continue
            if r.name not in single_colour:
                codes=lib.geom(r.name,'low').tcol;single_colour[r.name]=bool(np.all((np.asarray(codes)==16)|(np.asarray(codes)==24)))
            if single_colour[r.name]:out[n]=tuple(keep*np.array(colours.rgb(r.color),float)+(1-keep)*255)
        return out
    shades=display_colors(lib.colors)
    def blends(added,visible):
        """New pieces about as light as the pieces around them (black on dark
        grey, grey rock on grey rock): hard to pick out at a small size."""
        def light(i):c=shades.rgb(refs[i].color);return .3*c[0]+.59*c[1]+.11*c[2]
        lo=np.min([contacts.box(i)[0] for i in added],0)-ZOOM_REACH/2;hi=np.max([contacts.box(i)[1] for i in added],0)+ZOOM_REACH/2
        around=[i for i in visible if i not in added and np.all(contacts.box(i)[0]<=hi) and np.all(contacts.box(i)[1]>=lo)]
        if not around:return False
        return abs(np.mean([light(i) for i in added])-np.mean([light(i) for i in around]))<60
    def dark(ids):
        """Black or dark grey pieces, which show only by their thin edge
        lines on a dark model (brown and other colours keep their hue)."""
        c=np.array([shades.rgb(refs[i].color) for i in ids],float)
        return bool(np.all(c.max(1)-c.min(1)<25) and np.all(c@[.3,.59,.11]<110))
    def zoom_margin(ids):
        """Room left around a small build, so the first pieces of a subbuild
        are drawn about the size later steps show them, not a brick filling
        the page."""
        boxes=[contacts.box(i) for i in ids]
        size=float(np.linalg.norm(np.max([b[1] for b in boxes],0)-np.min([b[0] for b in boxes],0)))
        return float(np.clip((1-min(.88,size*6/1024))/2,.06,.3))
    def mask_of(selected,fit,view,margin=.06):
        low=perspective_render(selected,size=160,lib=lib,ssaa=1,highlight=False,fit_refs=fit,az=view[0],el=view[1],margin=margin)
        return np.abs(np.asarray(low).astype(int)-np.array(PAPER)).max(axis=2)>8,low.info['cam']
    def layers_of(before,added,direction):
        """Pieces laid in one step, split into the layers they stack in: the
        ones going in deepest (along the push) first."""
        d=np.asarray(direction if direction is not None else (0,1,0),float)
        depth={i:float(contacts.center([i])@d) for i in added};layers=[]
        for i in sorted(added,key=lambda i:-depth[i]):
            if layers and abs(depth[layers[-1][0]]-depth[i])<4:layers[-1].append(i)
            else:layers.append([i])
        # Layers only help when a piece rests on another new piece.
        if len(layers)<2 or (before and all(any(contacts.points(i,j) for j in before) for i in added)):return [list(added)]
        return layers
    def split_minis(minis):
        result=[]
        for m in minis:
            before=[i for i in m['visible'] if i not in set(m['added'])];shown=list(before)
            for layer in layers_of(before,m['added'],m.get('direction')):
                shown=shown+layer;result.append(dict(visible=list(shown),added=list(layer),direction=m.get('direction')))
        return result
    def clump(step,frame,hidden=True):
        """Pieces of one step that stack on each other rather than on the
        model: shown built up layer by layer in a callout, when the main
        picture hides part of the stack or the stack touches nothing built
        so far (laid loose in a gap until a later step bridges it: put
        together first, it is one thing set in place)."""
        added=list(step['added']);direction=step.get('direction')
        if len(added)<2 or direction is None or step['kind']!='part' or len(step['visible'])==len(added):return None
        others=[i for i in step['visible'] if i not in set(added)]
        owner={i:i for i in added}
        def root(i):
            while owner[i]!=i:i=owner[i]
            return i
        for a in added:
            for b in added:
                if a<b and contacts.points(a,b):owner[root(a)]=root(b)
        parts={}
        for i in added:parts.setdefault(root(i),[]).append(i)
        stacks=[]
        for comp in parts.values():
            if len(comp)<2:continue
            if all(any(contacts.points(i,j) for j in others) for i in comp):continue
            d=np.asarray(direction,float);depth={i:float(contacts.center([i])@d) for i in comp}
            layers=[]
            for i in sorted(comp,key=lambda i:-depth[i]):
                if layers and abs(depth[layers[-1][0]]-depth[i])<4:layers[-1].append(i)
                else:layers.append([i])
            if len(layers)>=2 and (hidden or not any(contacts.points(i,j) for i in comp for j in others)):stacks.append(layers)
        if not stacks:return None
        def signature(layers):return tuple(tuple(sorted((refs[i].name,refs[i].color) for i in layer)) for layer in layers)
        kinds={}
        for layers in stacks:kinds.setdefault(signature(layers),[]).append(layers)
        layers_list=max(kinds.values(),key=lambda v:(sum(len(l) for l in v[0])*len(v),len(v)))
        layers=layers_list[0];minis=[];shown=[]
        for layer in layers:
            shown=shown+layer;minis.append(dict(visible=list(shown),added=list(layer),direction=direction))
        return dict(minis=minis,copies=len(layers_list),targets=[[i for l in ls for i in l] for ls in layers_list],frame=frame)
    plans=[]
    for n,panel in enumerate(panels):
        progress(f'Arranging page {n+1}/{len(panels)}')
        step=panel['step'];k=keys[n];members=sets[n];fit_ids=list(fits[n]);added=set(step['added'])
        if k not in base:base[k]=np.eye(3) if (k is None or k in main_builds) else flat_frame(refs,members,previous_frame)
        frame0=base[k];previous_frame=frame0
        prefer=0
        if k not in state:
            coming=[]
            for m in range(n,len(panels)):
                if keys[m]!=k:break
                if panels[m]['step']['kind']=='part':coming.append(panels[m]['step'].get('direction'))
            prefer=pushes(frame0,coming)
        before=state.get(k)
        (o,view),turned,visibility,frame=choose(n,k,frame0,prefer)
        # (Of any colours when the picture hides one under another.)
        level=None if panel['minis'] else covered_layers(step) or clump_layers(step,hidden=score_at(n,frame0,(o,view))[2]<.4)
        # Every covered piece gets its own step, whatever the view: under one
        # shared outline a stack reads as a single piece.
        tiny=None
        if level is None and not panel['minis'] and step['kind']=='part' and not step.get('attachments') and len(added)>=2:
            # A piece that shows as a few pixels beside bigger ones of the
            # same step (a pin by two cheeks) is lost under their outlines:
            # it goes on first, in a step of its own, where the camera and a
            # close-up can look for it.
            x=score_at(n,frame0,(o,view))
            if len(x)>4 and x[3]<TINY_PX and x[4] is not None:tiny=x[4]
        if level is None and not panel['minis'] and step['kind']=='part' and not step.get('attachments') and len(added)>=2 and (tiny is not None or score_at(n,frame0,(o,view))[2]<.4 or len(added)>=3 and dark(step['added']) and blends(step['added'],step['visible'])):
            # Different pieces in separate spots, one of them hard to see (or
            # dark pieces on a dark model, where each spot is hard to find):
            # a printed step puts one spot on the page at a time (a repeated
            # pattern, the same pieces at each spot, stays one step).
            spots_=contacts.clusters(step['added'],gap=8.)
            # Spots with the same pieces stay together as one repeated pattern.
            kinds=[tuple(sorted((contacts.refs[i].name,contacts.refs[i].color) for i in g)) for g in spots_]
            if len(set(kinds))>1:
                order={i:x for x,i in enumerate(step['added'])};first_={}
                for g,kd in sorted(zip(spots_,kinds),key=lambda t:min(order[i] for i in t[0])):first_.setdefault(kd,len(first_))
                level={i:first_[kd] for g,kd in zip(spots_,kinds) for i in g}
                if tiny is not None and score_at(n,frame0,(o,view))[2]>=.4:
                    # Only the lost piece's spot comes apart; the rest stays one step.
                    mine=next(g for g in spots_ if tiny in g);level={i:0 if i in mine else 1 for i in step['added']}
                    if len(set(level.values()))<2:level=None
        if level:
            # The picture hides a piece laid under another of this step:
            # lay the lower one in a step of its own first.
            parts=split_layers(step,level);extra=len(parts)-1
            panels[n:n+1]=[dict(panel,step=q) for q in parts]
            keys[n:n+1]=[k]*len(parts);sets[n:n+1]=[sets[n]]*len(parts);fits[n:n+1]=[fits[n]]*len(parts)
            moved={key:v for key,v in scored.items() if key[0]<n}
            moved.update({(key[0]+extra,)+tuple(key[1:]):v for key,v in scored.items() if key[0]>n})
            scored.clear();scored.update(moved)
            panel=panels[n];step=panel['step'];added=set(step['added'])
            if before is None:state.pop(k,None)
            else:state[k]=before
            (o,view),turned,visibility,frame=choose(n,k,frame0,prefer)
        shown,views=display(frame)
        pulled=None
        # Parts that go on together the same way (a figure and its tail set
        # on the base at once) are drawn lifted together, like one subbuild.
        together=step.get('direction') is not None and all(a.get('direction') is not None and
            float(np.dot(a['direction'],step['direction']))>.95*np.linalg.norm(a['direction'])*np.linalg.norm(step['direction'])
            for a in step.get('attachments') or [])
        if step['kind']=='join' and not panel['minis'] and len(added)>=4 and together and (not step.get('attachments') or step.get('submodel')):
            # A subbuild that goes in from underneath (a jaw on its hinge)
            # meets a spot the model's underside hides: the model is turned
            # over for it, as printed instructions do, rather than drawn with
            # an arrow into a spot nobody can see.
            if o==0 and float((frame0@np.asarray(step['direction'],float))[1])<-.7:
                o=1;frame=TURN_OVER@frame0;shown,views=display(frame);state[k]=(o,view);turned=True
            # A finished subbuild is drawn a little way off along its path,
            # as printed instructions do, so the spot it goes into shows;
            # the camera must see both that spot and the subbuild.
            way=frame@np.asarray(step['direction'],float);way/=max(np.linalg.norm(way),1e-9)
            boxes=[contacts.box(i) for i in added];size=float(np.max(np.max([b[1] for b in boxes],0)-np.min([b[0] for b in boxes],0)))
            distance=float(np.clip(.9*size,60,200));distance=max(distance,min(240.,float(step.get('staging_distance') or 0)))
            seat=[j for j in step['visible'] if j not in added and any(contacts.points(i,j) for i in added)]
            # Share of the subbuild drawn off the rest of the model; one lifted
            # only a little beside its seat must stand almost wholly apart, or
            # the two halves read as one stacked on the other.
            apart=.7;aside=();strict=False
            if seat:
                # Drawn clear of the pieces it lands on, with a gap, not
                # sunk into them: the reader must see both apart.
                w=np.asarray(step['direction'],float);w/=max(np.linalg.norm(w),1e-9)
                def along(ids):
                    pts=[np.array([b[x][0],b[y][1],b[z][2]]) for b in (contacts.box(i) for i in ids) for x in (0,1) for y in (0,1) for z in (0,1)]
                    d=np.array(pts)@w;return float(d.min()),float(d.max())
                # Only pieces in the way count: a piece beside the subbuild
                # (the other half of a head) is slid past, not cleared.
                ax=int(np.argmax(np.abs(w)));across=[x for x in range(3) if x!=ax]
                # Each piece of the subbuild need only clear the pieces right
                # under it on its way in, not the whole height of its seat.
                # Measured square to the path and to the subbuild's own
                # bricks, so a tilted head is not taken for its bounding box.
                R=np.asarray(contacts.refs[min(added)].rot,float);cols=sorted(range(3),key=lambda c_:abs(R[:,c_]@w))[:2]
                u=R[:,cols[0]]-(R[:,cols[0]]@w)*w;u/=max(np.linalg.norm(u),1e-9);v_=np.cross(w,u);B=np.array([w,u,v_]);spans={}
                def span(i):
                    if i not in spans:
                        p_=contacts.refs[i];t_=contacts.lib.geom(p_.name,'low').tris.reshape(-1,3)@p_.rot.T+p_.pos
                        q_=t_@B.T if len(t_) else np.array([p_.pos@B.T]);spans[i]=(q_.min(0),q_.max(0))
                    return spans[i]
                def over(i,j):
                    (a0,a1),(b0,b1)=span(i),span(j)
                    return all(min(a1[x],b1[x])-max(a0[x],b0[x])>2 for x in (1,2)) and a0[0]<b0[0]
                block=[(i,j) for j in seat for i in added if over(i,j)]
                # A subbuild that slides in beside its seat (the second half
                # of a head) is drawn just off its spot: lifted its own height
                # it reads as stacked on top.
                lo_,hi_=min(span(i)[0][0] for i in added),max(span(i)[1][0] for i in added)
                near_=[j for j in step['visible'] if j not in added and any(contacts.near(i,j,2.) for i in added)] or seat
                beside=max(0.,min(hi_,max(span(j)[1][0] for j in near_))-max(lo_,min(span(j)[0][0] for j in near_)))
                if hi_-lo_>=72 and beside>.8*(hi_-lo_):
                    distance=float(np.clip(.45*size,40,120));apart=.95
                    # ...and seen square onto the seam, where the two halves
                    # stand side by side rather than one behind the other.
                    cb=np.mean([shown[i].pos for i in added],0)-np.mean([shown[j].pos for j in near_],0)
                    # Halves beside each other (not a lid over its box) must
                    # not overlap each other in the picture at all.
                    wn=np.asarray(way,float)/max(np.linalg.norm(way),1e-9);al=abs(float(cb@wn))
                    strict=float(np.linalg.norm(cb-(cb@wn)*wn))>1.5*al
                    if math.hypot(cb[0],cb[2])>8:
                        a0=math.degrees(math.atan2(cb[2],cb[0]))
                        aside=tuple(((a+180)%360-180,30) for b_ in (0,180) for a in (round(a0+b_-25),round(a0+b_+25)))
                if block:distance=max(distance,min(320.,max(span(i)[1][0]-span(j)[0][0] for i,j in block)+20.))
            pulled_shown=pull(shown,added,way,distance)
            if seat:
                # Seen from where both the subbuild and its spot show; if the
                # rest of the model hides one of them from every side, the
                # subbuild is drawn further out along its path.
                # The current view is kept if drawing the subbuild further
                # out is enough; turning the model for one join and back for
                # the next step costs the reader more than a longer arrow.
                # Looking down a little more (same side) comes next: it lifts
                # the subbuild's path clear of what stands in front of it.
                tries=[];trials={}
                def mover(pv):
                    # Parts going on together (a figure and its tail) must
                    # each show: the least seen of them counts.
                    whole=pv.scorer(step['visible'],added,fit_ids)
                    each=[pv.scorer(step['visible'],set(a['added']),fit_ids) for a in step.get('attachments') or [] if len(a['added'])>=4]
                    if len(each)<2:return whole
                    return lambda v:(min(e(v)[0] for e in each),)+tuple(whole(v)[1:])
                scored_={}
                def at(reach):
                    if reach not in scored_:
                        trial=pull(shown,added,way,distance*reach);pv=InstructionViews(trial,lib);trials[reach]=trial
                        scored_[reach]=(trial,pv.scorer(step['visible'],set(seat),fit_ids),mover(pv),pv.clearance(step['visible'],added,fit_ids,way*distance*reach,() if strict else seat))
                    return scored_[reach]
                # Drawn a little further out before looking down on it: from
                # high above a lifted subbuild looms over its foreshortened spot.
                low=view;high=(view[0],55) if view[1]<55 else None
                # A big subbuild lowered straight down is seen from the side
                # first, where it hangs above its spot instead of over it.
                if view[1]>30 and abs(float(np.asarray(way,float)[1]))>.8*float(np.linalg.norm(way)) and len(added)>=20:
                    low,high=(view[0],30),view
                for v,reach in [(low,1.),(low,1.6),(high,1.),(high,1.6),(low,2.4),(high,2.4)]:
                    if v is None:continue
                    trial,seat_at,move_at,clear_at=at(reach)
                    a_,b_=seat_at(v),move_at(v)
                    if a_[0]>=.35 and b_[0]>=.6 and clear_at(v)>=apart:tries=[(1.,-reach,v,trial,b_[0],distance*reach)];break
                for reach in (() if tries else (1.,1.6,2.4)):
                    trial=at(reach)[0];pv=InstructionViews(trial,lib)
                    seat_score=pv.scorer(step['visible'],set(seat),fit_ids);move_score=mover(pv)
                    # Halves side by side must not overlap each other in the picture.
                    clear_score=pv.clearance(step['visible'],added,fit_ids,way*distance*reach,() if strict else seat)
                    # ...and the subbuild drawn over open paper, not lying
                    # across another part of the model on its way in.
                    def shows(v,seat_score=seat_score,move_score=move_score,clear_score=clear_score):
                        a,b,c=seat_score(v),move_score(v),clear_score(v)
                        return min(a[0]/.35,b[0]/.6,c/apart,1.),a[0]+b[0]+c
                    pick=view
                    if shows(view)[0]<1:
                        better=max(UP_VIEWS+aside,key=lambda v:(round(shows(v)[0],1),-(abs((v[0]-view[0]+180)%360-180)/80+abs(v[1]-view[1])/25),shows(v)[1]))
                        if shows(better)[0]>shows(view)[0]:pick=better
                    tries.append((round(shows(pick)[0],2 if strict else 1),-reach,pick,trial,move_score(pick)[0],distance*reach))
                    if shows(pick)[0]>=1:break
                _,_,pick,pulled_shown,visibility,distance=max(tries,key=lambda x:(x[0],x[1]))
                if pick!=view:
                    turned=turned or turns(before,(o,pick));view=pick;state[k]=(o,view)
            pulled=dict(way=way,distance=distance)
            shown=pulled_shown
        elif step.get('direction') is not None and not panel['minis'] and float((frame@np.asarray(step['direction'],float))[1])>.9*np.linalg.norm(step['direction']):
            lift=lid_lift(step)
            if lift:
                way=frame@np.asarray(step['direction'],float);way/=max(np.linalg.norm(way),1e-9)
                pulled=dict(way=way,distance=lift);shown=pull(shown,added,way,lift)
        # Cutting the model away only when the new pieces are mostly hidden:
        # see-through pieces cost the reader more than a half-hidden one.
        ghosts=views.occluders(view,step['visible'],added,fit_ids) if visibility<.3 and not pulled else []
        if ghosts:visibility=views.score_without(view,[i for i in step['visible'] if i not in set(ghosts)],added,fit_ids)
        selected=[ldraw.Ref(shown[i].name,shown[i].color,shown[i].pos,shown[i].rot,step=1 if i in added else 0) for i in step['visible']]
        fit=[shown[i] for i in fit_ids]
        callout=None
        if panel['minis']:
            pieces=sorted({i for m in panel['minis'] for i in m['added']})
            cframe=flat_frame(refs,set(pieces))
            if pushes(cframe,[m['direction'] for m in panel['minis']]):cframe=TURN_OVER@cframe
            # A callout of more than four little pictures stops being a
            # glance: keep the plan's own steps rather than every layer.
            minis=split_minis(panel['minis'])
            if len(minis)>4:minis=panel['minis']
            callout=dict(minis=minis,copies=len(step.get('attachments') or [1]),targets=[list(step['added'])],frame=cframe)
            if step.get('attachments') and len(step['attachments'])>1:callout['targets']=[a['added'] for a in step['attachments']]
        # A stack needs its own little pictures only when the main one hides
        # a piece of it; two plates seen pressed on together read without.
        else:
            seen=score_at(n,frame0,(o,view));callout=clump(step,frame,hidden=seen[2]<.4)
            # A small piece among many, a few pixels on the page: a close-up
            # of its spot beside the model, pointing at it, as LEGO does for
            # little parts set into a busy build.
            if (callout is None and step['kind']=='part' and len(added)<=4 and len(step['visible'])>len(added)+6 and seen[3]<(ZOOM_DIM_PX if blends(added,step['visible']) else ZOOM_PX)
                    and spread(view,frame,added,fit_ids)<ZOOM_SPREAD):
                callout=dict(minis=[dict(visible=list(step['visible']),added=list(added),direction=None)],copies=1,targets=[list(added)],frame=frame,zoom=True)
        if callout:
            cshown,cviews=display(callout['frame']);everyone=sorted({i for m in callout['minis'] for i in m['visible']})
            def worst(v):return min(cviews.scorer(m['visible'],set(m['added']),everyone)(v)[0] for m in callout['minis'])
            callout['view']=view if not panel['minis'] else max(UP_VIEWS,key=lambda v:(round(worst(v),1),-abs((v[0]+40+180)%360-180)-abs(v[1]-30)))
            # A piece fixed under the one laid on it last (a plate hung
            # under a slope) is lost in the box's last picture: LEGO builds
            # such a pair the other way up, the top piece laid face down
            # and the hidden one pressed onto it, then turns it over.
            stages=callout['minis']
            if panel['minis'] and len(stages)>=2 and len(stages[-1]['added'])==1:
                earlier={i for m in stages[:-1] for i in m['added']}
                def lost(fr,v,minis):
                    _,vw=display(fr);return vw.scorer(everyone,earlier,everyone)(v)[2]
                if lost(callout['frame'],callout['view'],stages)<.25:
                    groups_=[list(m['added']) for m in stages][::-1]
                    joined=all(any(contacts.points(i,j) for i in g for j in sum(groups_[:k],[])) for k,g in enumerate(groups_) if k)
                    if joined:
                        rframe=TURN_OVER@callout['frame'];shown_=[];rminis=[]
                        downs=[m.get('direction') for m in stages][::-1]
                        for q,g in enumerate(groups_):
                            shown_=shown_+g;d=downs[q-1] if q else None
                            rminis.append(dict(visible=list(shown_),added=list(g),direction=None if d is None else list(-np.asarray(d,float))))
                        _,rviews=display(rframe)
                        def rworst(v):return min(rviews.scorer(m['visible'],set(m['added']),everyone)(v)[0] for m in rminis)
                        rview=max(UP_VIEWS,key=lambda v:(round(min(rworst(v),lost(rframe,v,rminis)),1),-abs((v[0]+40+180)%360-180)-abs(v[1]-30)))
                        if lost(rframe,rview,rminis)>=.4:callout.update(frame=rframe,minis=rminis,view=rview,turn=True)
            # Built lying flat in the box but standing up (or upside down)
            # on the model: the turn sign on the box's last picture says it
            # changes pose on its way to the model.
            if panel['minis'] and not callout.get('turn'):
                w=callout['frame'].T@np.array([0.,-1.,0.])
                if float((frame@w)[1])>-.5:callout['turn']=True
        # A subbuild joined in a pose far from the one it was last drawn in
        # (upside down, or tipped onto its side like an ear) gets a turn sign
        # beside it, as LEGO does.
        flip_sub=False
        if step['kind']=='join' and pulled:
            for q in reversed(plans):
                if q['step']['kind']=='part' and set(q['step']['visible'])<=added:
                    w=q['frame'].T@np.array([0.,-1.,0.]);flip_sub=float((frame@w)[1])>-.5;break
        plans.append(dict(step=step,key=k,orientation=o,view=view,turned=turned,flip_sub=flip_sub,added_px=float(score_at(n,frame0,(o,view))[1]),over=before is not None and before[0]!=o,visibility=visibility,frame=frame,
            ghosts=ghosts,fit_ids=fit_ids,callout=callout,pulled=pulled,margin=zoom_margin(fit_ids) if set(fit_ids)>=set(step['visible']) else .06))
        plans[-1]['mask'],cam=mask_of(selected,fit,view,plans[-1]['margin'])
        # A close-up cut off at its edges: what lies around the work there
        # is only context, and a callout may cover it, as in LEGO's books.
        m_=plans[-1]['mask']
        if m_[:,:2].any() or m_[:,-2:].any() or m_[:2].any() or m_[-2:].any():
            keep_=set(fit_ids)
            plans[-1]['core']=mask_of([r for i,r in zip(step['visible'],selected) if i in keep_],fit,view,plans[-1]['margin'])[0]
            # The new pieces must not run off the page or into its faded edge.
            plans[-1]['keep']=mask_of([r for i,r in zip(step['visible'],selected) if i in added],fit,view,plans[-1]['margin'])[0]
        # Where the callout's leader points, on the small picture.
        if callout:plans[-1]['spot']=image_pixel(cam,view,frame@contacts.center(callout['targets'][0]),160)
    # Page furniture: parts box, step number, turn sign, repeat badge.
    numbers={};previewed=set()
    def subbuild_preview(k,now=None):
        """The finished build this subbuild goes into, pale, with the
        subbuild itself in colour: the reader knows what is being made.
        When the pages start on a small part of it (now), that part is the
        one outlined, so the reader sees which bit of it they begin with."""
        mine=group_sets[k];now=set(now) if now else mine;holders=[h for h,g in enumerate(group_sets) if mine<g]
        if not holders:return None
        parent=min(holders,key=lambda h:len(group_sets[h]))
        frame=np.eye(3) if parent in main_builds else base.get(parent)
        if frame is None:frame=flat_frame(refs,group_sets[parent])
        shown,views=display(frame);ids=sorted(group_sets[parent])
        scorer=views.scorer(ids,now,ids)
        view=max(UP_VIEWS,key=lambda v:(round(scorer(v)[0],1),-abs((v[0]+40+180)%360-180)-abs(v[1]-30)))
        # A part that goes on the underside is shown from below, or the
        # outlined spot would be hidden.
        under=max(((a,-30) for a in (-40,40,140,-140)),key=lambda v:scorer(v)[0])
        if scorer(view)[0]<.3 and scorer(under)[0]>=scorer(view)[0]+.3:view=under
        # On a big model show only the neighbourhood of the place it goes.
        where=np.array([refs[i].pos for i in mine]);lo,hi=where.min(0)-20,where.max(0)+20
        everywhere=np.array([refs[i].pos for i in ids]);size=float(np.linalg.norm(hi-lo))
        fit=ids
        if float(np.linalg.norm(everywhere.max(0)-everywhere.min(0)))>1.3*size:
            fit=[i for i in ids if np.all(refs[i].pos>=lo-.35*size) and np.all(refs[i].pos<=hi+.35*size)]
        side=round(.33*P)
        # The rest of the build pale but in its own colours, so it is
        # recognisable; the subbuild in full colour, outlined like new pieces.
        chosen=[ldraw.Ref(shown[i].name,shown[i].color,shown[i].pos,shown[i].rot,step=1 if i in now else 0) for i in ids]
        tint=earlier_tint(chosen,.35)
        for n,i in enumerate(ids):
            if i in mine and i not in now:tint.pop(n,None)
        img=perspective_render(chosen,size=side,lib=lib,ssaa=max(ssaa,2),step=1,highlight=True,fit_refs=[shown[i] for i in fit],
            tint=tint,az=view[0],el=view[1],bg=PAPER,margin=.05)
        return preview_box(img.convert('RGB'),P)
    def lots_of(ids):
        lots={}
        for i in ids:key=(refs[i].name,refs[i].color);lots[key]=lots.get(key,0)+1
        return sorted(lots.items(),key=lambda x:(x[0][1],x[0][0]))
    # Subbuilds attached into another subbuild (a jaw into the head), not
    # onto the main model: their pages get the deeper tint.
    nested_keys=set()
    for x,p_ in enumerate(plans):
        if p_['step']['kind']!='join' or p_['key'] is None or p_['key'] in main_builds|chapters:continue
        moving=set(p_['step']['added'])
        for q_ in plans[:x]:
            if q_['key'] is not None and q_['key'] not in main_builds|chapters and q_['key']!=p_['key'] and set(q_['step']['visible'])<=moving:nested_keys.add(q_['key'])
    for n,plan in enumerate(plans,1):
        step=plan['step'];items=[]
        show_parts=step['kind']=='part' or plan['callout'] is not None
        lots=lots_of(step['added']) if show_parts else []
        k=plan['key'];plan['paper']=PAPER;thumb=None
        if k is not None and k not in main_builds:
            plan['paper']=PAPER if k in chapters else NESTED_PAPER if k in nested_keys else SUBBUILD_PAPER
            # On the first page of a subbuild, show where it goes: the
            # outermost one being started first, then each subbuild nested in
            # it when its own pages begin.
            outer=[h for h,g in enumerate(group_sets) if group_sets[k]<=g and h not in main_builds and h not in previewed and len(g)>=4]
            outer=max(outer,key=lambda h:len(group_sets[h])) if outer else None
            # Only where the reader starts on this assembly, not part way in.
            starts=n==1 or keys[n-2]!=k
            if step['kind']=='part' and starts and outer is not None and outer not in previewed:
                previewed.add(outer);thumb=subbuild_preview(outer,group_sets[k] if len(group_sets[k])<len(group_sets[outer]) else None)
                if thumb is not None:items.append((thumb,(P-margin-thumb.width,margin)))
        # Step number in the top-left corner, the parts for it beside it and
        # the turn sign under the number.
        number=str(n);npx=round(.085*P);nw,nh=text_box(number,npx)
        # The digits' top lines up with where the parts box's rounded
        # corner ends, so number and box read as one row.
        ink_top=ImageDraw.Draw(Image.new('L',(1,1))).textbbox((0,0),number,font=font(npx),anchor='lt')[1]
        ny=margin+round(.022*P)-ink_top
        items.append((('text',number,npx),(margin,ny)))
        x=margin+max(nw,round(.09*P))+round(.025*P)
        room=P-margin-x-((thumb.width+round(.03*P)) if thumb is not None else 0)
        box=parts_box(lots,lib,P,part_cache,limit=min(.6*P,room)) if lots else None
        if box is not None:items.append((box,(x,margin)))
        if plan['turned']:
            side=round(.09*P);items.append((turn_icon(side),(margin,ny+ink_top+nh+round(.02*P))))
        copies=step.get('copies',1)
        if copies>1 and step['kind']=='part':
            b=badge(f'{copies}x',P);items.append((b,(P-margin-b.width,P-margin-b.height)))
        rects=[]
        for item,(x,y0) in items:
            w,h=(text_box(item[1],item[2]) if isinstance(item,tuple) else item.size)
            rects.append((x-margin*.5,y0-margin*.5,x+w+margin*.5,y0+h+margin*.5))
        plan['items']=items;plan['rects']=rects;plan['lots']=lots;plan['tray']=box
    # Steps seen with the same camera share one model size and place, so the
    # model stays put while pieces are added.
    n=0
    while n<len(plans):
        end=n
        same=lambda a,b:a['key']==b['key'] and a['orientation']==b['orientation'] and a['view']==b['view'] and a['fit_ids']==b['fit_ids']
        while end+1<len(plans) and same(plans[end+1],plans[n]):end+=1
        mask=np.any([p['mask'] for p in plans[n:end+1]],axis=0)
        blocked=[r for p in plans[n:end+1] for r in p['rects']]
        keeps=[p['keep'] for p in plans[n:end+1] if p.get('keep') is not None]
        layout=place_model(mask,P,blocked,margin,keep=np.any(keeps,axis=0) if keeps else None)
        for p in plans[n:end+1]:p['layout']=layout
        n=end+1
    def callout_cells(callout,cell,plan=None):
        cshown,_=display(callout['frame']);everyone=sorted({i for m in callout['minis'] for i in m['visible']})
        fit=[cshown[i] for i in everyone];cells=[]
        if callout.get('zoom'):
            # A true close-up: the page's own camera and view, magnified on
            # the new pieces' spot, so it reads as the same model zoomed in
            # rather than another angle or a piece floating alone.
            m=callout['minis'][0];new=sorted(m['added']);v=callout['view']
            chosen=[ldraw.Ref(cshown[i].name,cshown[i].color,cshown[i].pos,cshown[i].rot,step=1 if i in set(new) else 0) for i in m['visible']]
            fitr=[cshown[i] for i in (plan['fit_ids'] if plan else m['visible'])];mg=plan['margin'] if plan else .06
            def big(Z):return perspective_render(chosen,size=Z,lib=lib,ssaa=1 if Z>cell else max(ssaa,2),step=1,highlight=True,fit_refs=fitr,az=v[0],el=v[1],bg=PAPER,margin=mg)
            lo=np.min([contacts.box(i)[0] for i in new],0);hi=np.max([contacts.box(i)[1] for i in new],0)
            corners=[callout['frame']@np.array([a,b,c]) for a in (lo[0],hi[0]) for b in (lo[1],hi[1]) for c in (lo[2],hi[2])]
            probe=128;cam=big(probe).info['cam'];pts=np.array([image_pixel(cam,v,c,probe) for c in corners])
            ext=max(float(np.ptp(pts[:,0])),float(np.ptp(pts[:,1])),.5)
            Z=int(min(4000,max(cell*1.5,.55*cell*probe/ext)))
            img=big(Z);cam=img.info['cam'];img=img.convert('RGB')
            c=np.mean([image_pixel(cam,v,q,Z) for q in corners],0)
            x0=int(round(min(max(c[0]-cell/2,0),Z-cell)));y0=int(round(min(max(c[1]-cell/2,0),Z-cell)))
            img=img.crop((x0,y0,x0+cell,y0+cell))
            pixels=np.asarray(img);red=(pixels[:,:,0]==RED[0])&(pixels[:,:,1]==RED[1])&(pixels[:,:,2]==RED[2])
            grown=np.asarray(Image.fromarray(red.astype(np.uint8)*255).filter(ImageFilter.MaxFilter(3)))>0
            pixels=pixels.copy();pixels[grown]=RED
            return [Image.fromarray(pixels)]
        def mini(m,Z):
            new=set(m['added'])
            chosen=[ldraw.Ref(cshown[i].name,cshown[i].color,cshown[i].pos,cshown[i].rot,step=1 if i in new else 0) for i in m['visible']]
            img=perspective_render(chosen,size=Z,lib=lib,ssaa=max(ssaa,2),step=1,highlight=len(callout['minis'])>1,fit_refs=fit,az=callout['view'][0],el=callout['view'][1],bg=CALLOUT,margin=.1)
            cam=img.info['cam'];img=img.convert('RGB')
            d=m.get('direction')
            if d is not None and len(m['visible'])>len(new):
                d=callout['frame']@np.asarray(d,float)
                if float(d[1])<=.9:
                    end=image_pixel(cam,callout['view'],callout['frame']@contacts.center(sorted(new)),Z)
                    start=image_pixel(cam,callout['view'],callout['frame']@contacts.center(sorted(new))-d*24,Z)
                    draw_arrow(ImageDraw.Draw(img),start,end,P,scale=.6)
            return img
        drawn=[mini(m,cell) for m in callout['minis']]
        # The camera is fitted to the subbuild's whole box, so a long thin
        # one (an arm) comes out small in its cell: drawn again larger, all
        # stages alike, and cropped to what was drawn.
        ink=[np.argwhere(np.abs(np.asarray(im,int)-np.array(CALLOUT)).max(axis=2)>12) for im in drawn]
        ink=np.concatenate([q for q in ink if len(q)]) if any(len(q) for q in ink) else None
        if ink is not None:
            (y0,x0),(y1,x1)=ink.min(0),ink.max(0);extent_=max(y1-y0,x1-x0)+1
            f=min(2.2,.78*cell/extent_)
            if f>1.15:
                Z=int(round(cell*f));cy,cx=(y0+y1)/2*f,(x0+x1)/2*f
                left=int(np.clip(round(cx-cell/2),0,Z-cell));top=int(np.clip(round(cy-cell/2),0,Z-cell))
                drawn=[mini(m,Z).crop((left,top,left+cell,top+cell)) for m in callout['minis']]
        for m,img in zip(callout['minis'],drawn):
            if callout.get('turn') and m is callout['minis'][-1]:
                icon=turn_icon(round(.3*cell));img.paste(icon,(cell-icon.width-round(.04*cell),round(.04*cell)),icon)
            cells.append(img)
        return cells
    page_info=[];html_pages=[];current=None
    for n,plan in enumerate(plans,1):
        progress(f'Illustrating step {n}/{len(plans)}')
        step=plan['step'];added=set(step['added']);frame=plan['frame'];view=plan['view'];k=plan['key']
        shown,_=display(frame)
        if plan['pulled']:shown=pull(shown,added,plan['pulled']['way'],plan['pulled']['distance'])
        s,ox,oy=plan['layout'];callout_img=None;callout_at=None
        if plan['callout']:
            c=plan['callout'];cell=round((.27 if c.get('zoom') else .24 if len(c['minis'])<=2 else .22 if len(c['minis'])==3 else .16 if len(c['minis'])==4 else .13)*P)
            callout_img=callout_box(callout_cells(c,cell,plan),c['copies'],P,fill=PAPER if c.get('zoom') else None)
            header=max(r[3] for r in plan['rects'])
            w,h=callout_img.size
            corners=[(P-margin-w,margin),(P-margin-w,P-margin-h),(margin,P-margin-h),(margin,header+round(.01*P)),(P-margin-w,header+round(.01*P))]
            G=plan['mask'].shape[0]
            def overlap(rect,layout):
                s,ox,oy=layout;x,y=rect;side=s*P;m=plan.get('core',plan['mask']);ys,xs=np.nonzero(m)
                px=ox+(xs+.5)/G*side;py=oy+(ys+.5)/G*side
                return int(((px>x-margin*.5)&(px<x+w+margin*.5)&(py>y-margin*.5)&(py<y+h+margin*.5)).sum())
            def clear(rect):
                x,y=rect
                return x>=0 and y>=0 and x+w<=P and y+h<=P and not any(x<r[2] and x+w>r[0] and y<r[3] and y+h>r[1] for r in plan['rects'])
            corners=[c_ for c_ in corners if clear(c_)] or [(P-margin-w,P-margin-h)]
            def reach(rect):
                # The callout sits near the spot it points to, so its
                # leader stays short rather than crossing the model.
                s,ox,oy=plan['layout'];x,y=rect;side=s*P
                t=np.array([ox,oy])+np.asarray(plan['spot'],float)/G*side
                return float(np.linalg.norm(t-np.clip(t,[x,y],[x+w,y+h])))
            def crossing(rect):
                # Model drawn under the leader line: a leader run across the
                # model reads as part of it, and hides what it crosses.
                s,ox,oy=plan['layout'];x,y=rect;side=s*P;m=plan['mask']
                t=np.array([ox,oy])+np.asarray(plan['spot'],float)/G*side
                a=np.clip(t,[x,y],[x+w,y+h]);hits=0
                for f in np.linspace(0,.85,24):
                    q=(a+(t-a)*f-np.array([ox,oy]))/side*G;i,j=int(q[1]),int(q[0])
                    hits+=0<=i<G and 0<=j<G and bool(m[i,j])
                return hits
            best=min(corners,key=lambda r:(overlap(r,plan['layout'])>0,overlap(r,plan['layout'])//200,crossing(r)>4,reach(r)))
            if overlap(best,plan['layout'])>0:
                options=[(place_model(plan['mask'],P,plan['rects'],margin,soft=[(r[0]-margin*.5,r[1]-margin*.5,r[0]+w+margin*.5,r[1]+h+margin*.5)],core=plan.get('core'),keep=plan.get('keep')),r) for r in corners]
                (s,ox,oy),best=max(options,key=lambda o:o[0][0])
            elif crossing(best)>4:
                # Room for the callout beside its spot, if the model gives up
                # little size for it.
                options=[(place_model(plan['mask'],P,plan['rects'],margin,soft=[(r[0]-margin*.5,r[1]-margin*.5,r[0]+w+margin*.5,r[1]+h+margin*.5)],core=plan.get('core'),keep=plan.get('keep')),r) for r in corners if crossing(r)<=4]
                if options:
                    lay,r=max(options,key=lambda o:o[0][0])
                    if lay[0]>=.85*plan['layout'][0]:(s,ox,oy),best=lay,r
            callout_at=best
        S=max(32,round(s*P))
        selected=[ldraw.Ref(shown[i].name,shown[i].color,shown[i].pos,shown[i].rot,step=1 if i in added else 0) for i in step['visible']]
        fit=[shown[i] for i in plan['fit_ids']]
        # Earlier pieces keep their true colours, as in printed booklets;
        # the red outline alone marks what is new.
        earlier={}
        img=perspective_render(selected,size=S,lib=lib,ssaa=ssaa,step=1,highlight=True,fit_refs=fit,az=view[0],el=view[1],bg=plan['paper'],tint=earlier,margin=plan['margin'])
        cam=img.info['cam']
        if plan['ghosts']:
            # Cut away what hides the new pieces, and keep it as a faint
            # translucent ghost so the surroundings still read.
            hidden=set(plan['ghosts'])
            kept=[n for n,i in enumerate(step['visible']) if i not in hidden]
            clear_img=perspective_render([selected[n] for n in kept],size=S,lib=lib,ssaa=ssaa,step=1,highlight=True,fit_refs=fit,az=view[0],el=view[1],bg=plan['paper'],
                tint={m:earlier[n] for m,n in enumerate(kept) if n in earlier},margin=plan['margin'])
            full=np.asarray(img).astype(float);cut=np.asarray(clear_img).astype(float)
            differs=np.abs(full-cut).max(axis=2)>6
            differs&=~((cut[:,:,0]==RED[0])&(cut[:,:,1]==RED[1])&(cut[:,:,2]==RED[2]))
            blend=cut.copy();blend[differs]=cut[differs]*.72+full[differs]*.28
            img=Image.fromarray(blend.round().astype(np.uint8))
        pixels=np.asarray(img);red=(pixels[:,:,0]==RED[0])&(pixels[:,:,1]==RED[1])&(pixels[:,:,2]==RED[2])
        expanded=np.asarray(Image.fromarray(red.astype(np.uint8)*255).filter(ImageFilter.MaxFilter(2*max(1,round(S/320))+1)))>0
        pixels=pixels.copy();pixels[expanded]=RED
        # New pieces that touch in the picture share one outline; a thin red
        # seam between them shows where one piece ends and the next begins.
        if step['kind']=='part' and 2<=len(added)<=12:
            try:pixels[piece_seams(selected,step['visible'],added,plan['ghosts'],view,cam,S,lib)]=RED
            except ValueError:pass
        img=Image.fromarray(pixels)
        draw=ImageDraw.Draw(img);arrows=0
        operations=step.get('attachments') or [dict(added=ids,direction=d,staging_distance=step.get('staging_distance')) for ids,d in step.get('moves') or [(step['added'],step.get('direction'))]]
        for operation in operations:
            if operation.get('direction') is None:continue
            direction=frame@np.asarray(operation['direction'],float)
            # A piece pressed straight down onto studs needs no arrow, as in
            # printed instructions; pieces going in sideways or from below,
            # and subbuilds slid into place, get one per spot.
            if float(direction[1])>.9 and step['kind']!='join' and not plan['pulled']:continue
            others=[i for i in step['visible'] if i not in added]
            groups_here=[list(operation['added'])] if step['kind']=='join' else contacts.clusters(operation['added'])
            for cluster in groups_here:
                points=[p for i in cluster for j in others for p in contacts.points(i,j)]
                center=np.mean(points,axis=0) if points else contacts.center(cluster)
                center=frame@center;length=plan['pulled']['distance'] if plan['pulled'] else min(30,operation.get('staging_distance') or 30)
                end=image_pixel(cam,view,center,S);start=image_pixel(cam,view,center-direction*length,S)
                # Seen end-on an arrow shrinks to a dot: keep it long enough to read.
                delta=start-end;shortest=.09*P
                # One pointing almost straight into the page is only a head.
                across=max(np.linalg.norm(image_pixel(cam,view,center+axis*length,S)-end) for axis in np.eye(3))
                if np.linalg.norm(delta)<.15*across:continue
                if np.linalg.norm(delta)<shortest:start=end+delta/np.linalg.norm(delta)*shortest
                if plan['pulled']:start=end+(start-end)*.92
                elif plan['callout'] is not None and step['kind']=='join':
                    # The callout's leader already says where it goes: a
                    # short arrow at the spot shows only the way in.
                    start=end+(start-end)/max(1.,np.linalg.norm(start-end)/(.12*P))
                elif step['kind']=='join':start=end+(start-end)*1.6
                # Keep the whole arrow on the page, not just on the render.
                lo=np.array([max(12,-ox+12),max(12,-oy+12)]);hi=np.array([min(S,P-ox)-12,min(S,P-oy)-12])
                arrows+=draw_arrow(draw,np.clip(start,lo,hi),end,P)
        img=fade_cut_edges(img,plan['paper'],round(.06*P))
        panel_img=Image.new('RGB',(P,P),plan['paper']);panel_img.paste(img,(round(ox),round(oy)))
        # A close-up run off the page fades out at the page's edge too.
        if ox<0 or oy<0 or ox+S>P or oy+S>P:panel_img=fade_cut_edges(panel_img,plan['paper'],round(.06*P))
        d=ImageDraw.Draw(panel_img)
        if plan.get('flip_sub'):
            corners=[frame@np.array([b[c][0],b[c2][1],b[c3][2]])-plan['pulled']['way']*plan['pulled']['distance']
                for b in (contacts.box(i) for i in added) for c in (0,1) for c2 in (0,1) for c3 in (0,1)]
            xy=np.array([image_pixel(cam,view,c_,S) for c_ in corners])+np.array([ox,oy])
            (bx0,by0),(bx1,by1)=xy.min(0),xy.max(0);side=round(.07*P);gap=round(.015*P)
            # Beside the subbuild, clear of the step number, the model's own
            # turn sign and the parts box.
            taken=list(plan['rects'])+[(0,0,margin+.17*P,margin+.2*P)]
            paper=np.array(plan['paper'],float)
            def blank(x,y):
                # Only on bare paper, so the sign sits beside the subbuild
                # rather than on the model.
                region=np.asarray(panel_img.crop((round(x),round(y),round(x)+side,round(y)+side)).convert('RGB'),float)
                return float((np.abs(region-paper).max(axis=2)<14).mean())>=.92
            def free(x,y):return (margin<=x<=P-margin-side and margin<=y<=P-margin-side and not any(x<r[2] and x+side>r[0] and y<r[3] and y+side>r[1] for r in taken)
                and blank(x,y))
            mid=(by0+by1)/2-side/2
            spots=[(bx0-side-gap,mid),(bx1+gap,mid),(bx0-side-gap,by0),(bx1+gap,by0),(bx0-side-gap,by1-side),(bx1+gap,by1-side),(bx0,by1+gap),(bx1-side,by1+gap),
                ((bx0+bx1)/2-side/2,by0-side-gap)]
            x,y=next((q for q in spots if free(*q)),spots[1])
            x=min(max(x,margin),P-margin-side);y=min(max(y,margin),P-margin-side)
            icon=turn_icon(side);panel_img.paste(icon,(round(x),round(y)),icon)
        if callout_img is not None:
            x,y=callout_at;w,h=callout_img.size
            for target in plan['callout']['targets'][:4]:
                t=image_pixel(cam,view,frame@contacts.center(target),S)+np.array([ox,oy])
                start=np.array([min(max(t[0],x),x+w),min(max(t[1],y),y+h)],float)
                if np.linalg.norm(t-start)>margin:
                    t=t-(t-start)/np.linalg.norm(t-start)*round(.012*P)
                    draw_arrow(d,start,t,P,color=INK,scale=.55)
            panel_img.paste(callout_img,(round(x),round(y)),callout_img)
        for item,(x,y) in plan['items']:
            if isinstance(item,tuple):d.text((x,y),item[1],font=font(item[2]),fill=INK,anchor='lt')
            else:panel_img.paste(item,(round(x),round(y)),item)
        name=f'step-{n:04}.png';panel_img.save(out/name)
        tray=plan['tray'] if plan['tray'] is not None else Image.new('RGBA',(8,8),(0,0,0,0))
        tray.save(out/f'parts-{n:04}.png')
        # Text the app shows beside the picture.
        build=sets[n-1]
        if k is None or k in main_builds or len(build)<2:title=''
        else:title='Subbuild '+str(numbers.setdefault(k,len(numbers)+1))
        colour=lambda c:lib.colors.by_code.get(c,{}).get('name',str(c))
        labels=', '.join(f'{q}x {colour(c)} {part.replace(".dat","")}' for (part,c),q in plan['lots']) if plan['lots'] else 'Attach the finished subbuild'
        action=[]
        if plan['turned']:action.append('Turn the model over' if plan['over'] else 'Turn the model')
        if plan['callout']:action.append('Build the small assembly in the box first')
        loose=len(refs)>1 and len(groups[step['group']-1])==1 and step['kind']=='part' and step.get('direction') is None
        if loose:title='Unattached piece';action.append('Set aside: connection not confirmed in the saved model.')
        page_info.append(dict(title=title,parts=labels,action='. '.join(action),kind=step['kind'],assembly=k,local_build_frame=step['kind']=='part',
            orientation=plan['orientation'],view=list(view),frame=[round(float(v),3) for v in frame.ravel()],turn=bool(plan['turned']),
            added_visibility=plan['visibility'],added_px=round(plan.get('added_px',0)),added_ids=sorted(int(i) for i in plan['step']['added']),fit_count=len(plan.get('fit_ids') or ()),arrows=arrows,callout=len(plan['callout']['minis']) if plan['callout'] else 0,
            callout_kind=('zoom' if plan['callout'].get('zoom') else 'subbuild' if panels[n-1]['minis'] else 'stack') if plan['callout'] else None,
            pieces=len(step['added']),model_scale=round(s,2),ghosted=plan['ghosts']))
        wide=step['kind']=='join' and not plan['callout'] and len(step['added'])>12
        if title!=current:
            if current:html_pages.append('</div></section>')
            if title:html_pages.append(f'<section class="sub"><h2>{html.escape(title)}</h2><div class="grid">')
            current=title
        html_pages.append(f'<img class="panel{" wide" if wide else ""}" src="{name}" alt="Step {n}">')
    if current:html_pages.append('</div></section>')
    (out/'pages.json').write_text(json.dumps(page_info,indent=1))
    progress('Rendering cover and parts list')
    perspective_render(refs,size=P,lib=lib,ssaa=ssaa,highlight=False,az=showcase[0],el=showcase[1]).save(out/'cover.png')
    inventory=[]
    for index,((name,color),q) in enumerate(lots_of(range(len(refs))),1):
        file=f'inventory-{index:03}.png';part_image(name,color,lib,part_cache,.9*P/1024,.05*P,.16*P,PAPER).save(out/file)
        inventory.append(f'<figure><img src="{file}"><figcaption>{q}x</figcaption></figure>')
    notes=('<h2>Assembly notes</h2><ul>'+''.join('<li>'+html.escape(w)+'</li>' for w in warnings)+'</ul>') if warnings else ''
    cover=f'<section class="cover"><img src="cover.png" alt="Finished model"><p>{len(refs)} pieces · {len(plans)} steps</p>{notes}</section>'
    style=('body{font:16px -apple-system,Helvetica,Arial,sans-serif;background:#d9e4ee;margin:0;color:#1c1c1c}'
        'main{max-width:1500px;margin:0 auto;padding:18px}'
        '.grid{display:grid;grid-template-columns:repeat(2,minmax(0,1fr));gap:14px}'
        '.panel{width:100%;height:auto;background:white;border-radius:8px;display:block;box-shadow:0 1px 2px #0002}'
        '.panel.wide{grid-column:1/-1}'
        '.sub{grid-column:1/-1;background:#e8eef6;border:2px solid #b9c7da;border-radius:12px;padding:12px 14px 14px}'
        '.sub h2{margin:0 0 10px;font-size:18px;color:#3b5574}'
        '.finish{grid-column:1/-1;background:white;border-radius:8px;padding:24px;text-align:center;margin-top:24px}'
        '.finish img{max-width:100%;max-height:80vh}'
        '.cover{grid-column:1/-1;background:white;border-radius:8px;padding:24px;text-align:center;margin-bottom:24px}'
        '.cover img{max-width:100%;max-height:80vh}.cover p{font-size:22px;font-weight:600}'
        '.inventory{grid-column:1/-1;background:white;border-radius:8px;padding:20px;margin-top:24px}'
        '.inventory div{display:flex;flex-wrap:wrap;gap:18px;align-items:flex-end}'
        'figure{margin:0;display:flex;flex-direction:column;align-items:flex-start}figcaption{font-weight:700}'
        '@media print{body{background:white}.panel{box-shadow:none;border:1px solid #ccc;break-inside:avoid}}')
    # The book ends, as printed ones do, on the finished model.
    finish='<section class="finish"><img src="cover.png" alt="Finished model"></section>'
    body=cover+'<div class="grid">'+''.join(html_pages)+'</div>'+finish+'<section class="inventory"><h2>Parts list</h2><div>'+''.join(inventory)+'</div></section>'
    (out/'instructions.html').write_text('<!doctype html><meta charset="utf-8"><title>Building instructions</title><style>'+style+'</style><main>'+body+'</main>')
    return dict(images=['cover.png'],document='instructions.html',pages=page_info,steps=len(plans),groups=len(groups),warnings=warnings,
        status=f'Building instructions: {len(plans)} steps for {len(refs)} pieces.')


def keep_awake():
    """A render takes minutes of CPU: run it at full speed and keep the Mac
    from going to sleep until this process ends."""
    if sys.platform!='darwin':return
    # Started by an app in the background, the process is put in the
    # background band and runs five times slower on the efficiency cores.
    try:os.setpriority(os.PRIO_DARWIN_PROCESS,0,0)
    except (AttributeError,OSError):pass
    import subprocess
    try:subprocess.Popen(['/usr/bin/caffeinate','-i','-w',str(os.getpid())],stdin=subprocess.DEVNULL,stdout=subprocess.DEVNULL,stderr=subprocess.DEVNULL)
    except OSError:pass

def main():
    job=json.load(sys.stdin);out=Path(job['out'])
    keep_awake()
    sys.path.insert(0,job['bench'])
    sys.path.insert(0,str(Path(job['bench']).parent/'cad/app/src'))
    import os
    os.environ.setdefault('BENCH_SHADOW',job['shadow'])
    os.environ.setdefault('CAD_RAY_LIBRARY',str(Path(job['bench']).parent/'studio_rays.dylib'))
    import ldraw,snaps,physics
    # Same five-ray, same-tolerance triangle parity test as the oracle, using
    # cached native BVHs instead of allocating point-by-triangle tensors.
    reference_inside=physics.narrow_inside;inside_scenes={}
    def accelerated_inside(body,points):
        name=body.shape.name
        if name not in inside_scenes:
            triangles=physics.mesh_tris(name)
            inside_scenes[name]=Rays(triangles,np.zeros((len(triangles),3))) if len(triangles) else None
        scene=inside_scenes[name]
        result=scene.inside((points-body.t)@body.R,physics._RAYS) if scene is not None else None
        return reference_inside(body,points) if result is None else result
    physics.narrow_inside=accelerated_inside
    # Match CAD's corrected LDCad default: finger connectors are centered.
    original=snaps.make_conns
    def centered(kind,p,src,rule='ldcad'):
        if kind=='SNAP_FGR' and rule=='ldcad' and 'center' not in p:p=dict(p,center='true')
        return original(kind,p,src,rule)
    snaps.make_conns=centered
    lib=ldraw.get_library()
    refs=[ldraw.Ref(p['name'],p['color'],np.array(p['pos']),np.array(p['rot']).reshape(3,3).T,step=1) for p in job['parts']]
    if not refs:raise ValueError('The build has no pieces')
    for r in refs:lib.geom(r.name,'low')  # Refuse partial output with missing geometry.
    high_quality=job.get('high_quality',False)
    native=configure_render(high_quality)
    progress(f'Rendering mode: {"high quality" if high_quality else "fast CAD-style"}; native rasterizer: {native}')
    # Optional sub-model path of each part, outermost first (LDraw files).
    paths=[tuple(p.get('build') or ()) for p in job['parts']]
    if not any(paths):paths=None
    if job['kind']=='instructions':result=instructions(refs,lib,out,job['size'],job.get('plan_only',False),paths)
    else:
        images=[]
        if high_quality:progress('Preparing shared smooth studio geometry and ray accelerator')
        scene=studio_scene(refs,lib) if high_quality else None
        for i,az in enumerate([-35,55,145,235]):
            name=f'studio-{i+1}.png'
            if high_quality:studio(refs,lib,out/name,job['size'],az,samples=job.get('samples',4),scene=scene)
            else:
                import render
                render.render_refs(refs,size=job['size'],az=az,el=28,lib=lib,ssaa=1,highlight=False).save(out/name)
            images.append(name)
            print(json.dumps(dict(image=name)),flush=True)
        result=dict(images=images,status='Glossy ray-cast studio views with sampled soft shadows.' if high_quality else 'Fast CAD-style views: flat shading and edges, no ray tracing or shadows.')
    print(json.dumps({'result':result}),flush=True)


if __name__=='__main__':
    try:main()
    except Exception as error:
        if not isinstance(error,ValueError):
            import traceback
            traceback.print_exc(file=sys.stderr)
        print(json.dumps({'error':f'{type(error).__name__}: {error}'}),flush=True);sys.exit(1)




