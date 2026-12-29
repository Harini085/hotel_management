"""Autonomous event-driven hotel operations. Python 3.10+, no dependencies."""
import argparse, collections, getpass, importlib, json, os, re, sys, time, urllib.request, urllib.error
import policy
from pathlib import Path
from policy import choose_room, preferences, eligible, SIZE, minutes, classify, response

POLICY_MTIME = Path(policy.__file__).stat().st_mtime_ns

def reload_policy():
    global POLICY_MTIME, choose_room, preferences, eligible, SIZE, minutes, classify, response
    try:
        current=Path(policy.__file__).stat().st_mtime_ns
        if current == POLICY_MTIME:return
        importlib.invalidate_caches()
        importlib.reload(policy)
        choose_room, preferences, eligible, SIZE, minutes, classify, response = (
            policy.choose_room, policy.preferences, policy.eligible, policy.SIZE,
            policy.minutes, policy.classify, policy.response)
        POLICY_MTIME=current
        print('Updated policy loaded without interrupting the hotel session.',flush=True)
    except (OSError,SyntaxError,ImportError) as e:
        print('Policy reload failed; keeping prior references:',type(e).__name__,flush=True)

BASE='https://ai-interview.azzurrohotels.com/api/hotel/v1'
ROOT=Path(__file__).resolve().parent
class Api:
    def __init__(self,key,base=BASE):
        self.key=key; self.base=base.rstrip('/'); self.last=0.; self.hotel_time='06:00'
    def call(self,path,body=None,_retry=0):
        delay=.26-(time.monotonic()-self.last)
        if delay>0: time.sleep(delay)
        self.last=time.monotonic()
        req=urllib.request.Request(self.base+'/'+path.lstrip('/'),
          data=None if body is None else json.dumps(body).encode(),
          headers={'Authorization':'Bearer '+self.key,'Content-Type':'application/json','Accept':'application/json'},
          method='GET' if body is None else 'POST')
        try:
            with urllib.request.urlopen(req,timeout=5) as r: data=json.load(r)
            if 'hotel_time' in data: self.hotel_time=data['hotel_time']
            return data
        except urllib.error.HTTPError as e:
            raw=e.read().decode(errors='replace')
            try: data=json.loads(raw)
            except ValueError: data={'error':raw[:300]}
            if 'hotel_time' in data: self.hotel_time=data['hotel_time']
            if e.code==401: raise RuntimeError('Authorization failed. Check hotel API key.')
            if e.code==429: time.sleep(1)
            if e.code==503 and _retry<1 and (body is not None or path.startswith('events')):
                print(f'[{self.hotel_time}] Temporary 503 on {path}; retrying once.',flush=True)
                return self.call(path,body,_retry+1)
            if e.code in (400,409) and path=='reply' and re.search(r'already (?:answered|replied)|already has a reply',str(data),re.I):
                return {'ok':True,'already_replied':True}
            print(f'[{self.hotel_time}] HTTP {e.code} {path}: {data.get("error",data.get("message","request rejected"))}',flush=True)
            return None
        except (OSError,ValueError) as e:
            print(f'[{self.hotel_time}] API temporarily unavailable: {type(e).__name__}',flush=True)
            return None

class Hotel:
    def __init__(self,api):
        self.api=api; self.cursor=0; self.rooms={}; self.bookings={}; self.overlays={}
        self.waiting={}; self.messages={}; self.replied=set(); self.repairs={}; self.repair_active=None
        self.cleaning={}; self.dirty_since={}; self.blocked=set(); self.notices=[];self.relocations=set();self.notice_clean={};self.reopen_at={}
        self.seen=set(); self.last_report=-60; self.last_rooms=-60;self.last_status=0;self.finished=False
        self.failures={}; self.stats=collections.Counter(); self.last_heartbeat=0; self.override_seen=set();self.checkpoint=ROOT/'session.json'
    @property
    def now(self): return minutes(self.api.hotel_time) or 0
    def log(self,msg): print(f'[{self.api.hotel_time}] {msg}',flush=True)
    def report(self):
        first=self.api.call('bookings')
        if not first:return
        rows=list(first.get('bookings',[]))
        for p in range(2,int(first.get('pages',1))+1):
            data=self.api.call(f'bookings?page={p}')
            if data: rows.extend(data.get('bookings',[]))
        report_min=minutes(first.get('report_time')) or 0
        for b in rows:
            bid=b['booking_id']
            self.bookings.setdefault(bid,{}).update(b)
            for at,patch in self.overlays.get(bid,[]):
                if at>=report_min:self.bookings[bid].update(patch)
        self.last_report=self.now
        self.log(f'Booking report: {len(rows)} rows (as of {first.get("report_time")})')
    def sync_rooms(self):
        data=self.api.call('rooms')
        if not data:return False
        for r in data.get('rooms',[]):
            n=r['room']; self.rooms[n]=r
            if not r.get('clean') and not r.get('occupied_by'):
                self.dirty_since.setdefault(n,self.now)
            else:self.dirty_since.pop(n,None)
            if r.get('cleaner_inside'): self.cleaning.setdefault(n,self.now+30)
            elif r.get('clean'): self.cleaning.pop(n,None)
        self.last_rooms=self.now
        return True
    def patch(self,bid,patch,at):
        if not bid:return
        self.bookings.setdefault(bid,{'booking_id':bid}).update(patch)
        self.overlays.setdefault(bid,[]).append((at,patch))
    def event(self,e):
        eid=e.get('event_id'); typ=e.get('type'); d=e.get('data') or {}
        if eid in self.seen:return
        self.seen.add(eid)
        at=minutes(e.get('occurred_at')) or self.now; bid=d.get('booking_id')
        self.log(f'EVENT {typ}: {json.dumps(d,ensure_ascii=False)}')
        if typ=='booking.created':
            b=d.get('booking',d); bid=b.get('booking_id',bid)
            self.patch(bid,b,at)
        elif typ=='booking.changed':
            patch=d.get('changes',d.get('changed',d.get('booking',{})))
            if not isinstance(patch,dict): patch={}
            patch={**{k:v for k,v in d.items() if k in ('room_type','children','step_free','nights','comment','arrival_time','status','room')},**patch}
            if d.get('field') and ('value' in d or 'new_value' in d):patch[d['field']]=d.get('value',d.get('new_value'))
            self.patch(bid,patch,at)
        elif typ=='booking.cancelled':
            self.patch(bid,{'status':'cancelled'},at); self.waiting.pop(bid,None)
        elif typ=='guest.arrived':
            self.patch(bid,{'status':'arrived'},at); self.waiting[bid]=at
        elif typ=='guest.checked_out':
            self.patch(bid,{'status':'checked_out','room':None},at); self.waiting.pop(bid,None)
            room=d.get('room')
            if room in self.rooms and self.rooms[room].get('occupied_by') in (None,bid):
                self.rooms[room].update(occupied_by=None,clean=False,cleaner_inside=False)
                self.dirty_since[room]=at
        elif typ=='cleaning.finished':
            room=d.get('room');self.cleaning.pop(room,None);self.dirty_since.pop(room,None)
            if room in self.rooms and not self.rooms[room].get('occupied_by'):self.rooms[room].update(clean=True,cleaner_inside=False)
        elif typ=='repair.finished':
            room=d.get('room')
            if self.repair_active and self.repair_active[0]==room:self.repair_active=None
        elif typ=='message.received':
            mid=d.get('message_id')
            if mid and mid not in self.replied:self.messages[mid]=(at,d)
        elif typ=='notice': self.notice(str(d.get('text','')),at)
    def notice(self,t,at):
        self.notices.append(t); self.log('*** URGENT NOTICE *** '+t)
        low=t.lower(); rooms={int(n) for n in re.findall(r'\b[1-4]0[1-5]\b',t)}
        floors={int(n) for n in re.findall(r'\bfloor\s+([1-4])\b',low)}
        words={'first':1,'second':2,'third':3,'fourth':4,'ground':1}
        for word,n in words.items():
            if re.search(rf'\b{word} floor\b',low):floors.add(n)
        # A blocked stair/fire route can restrict every floor above the affected floor.
        # The closure is distinct from closing the named floor itself.
        if re.search(r'(?:above|higher than) (?:that|the|this) floor',low) and floors and re.search(r'nobody|no one|no guests?|cannot stay|must not stay|not safe|fire door|evacuat',low):
            limit=min(floors)
            affected={n for n in self.rooms if n//100>limit}
            self.blocked.update(affected);self.relocations.update(affected)
            self.log(f'Blocked rooms above floor {limit}: {sorted(affected)}; relocating occupants.')
            return
        if re.search(r'evacuat|close|out of (?:service|use)|unusable|unsafe|must (?:be|remain) empty|empty and clean|keep .*empty|clear .*room|vacat|move .*out|no (?:guest|one)|relocat',low):
            affected=rooms|{n for n in self.rooms if n//100 in floors}
            self.blocked.update(affected); self.relocations.update(affected)
            deadline=minutes(t)
            if re.search(r'clean|inspect',low):
                for n in affected:self.notice_clean[n]=deadline or at+120
            duration=re.search(r'(?:for|next)\s+(one|two|three|four|\d+)\s*(hours?|minutes?)',low)
            until=re.search(r'until\s+(\d{1,2}:\d{2}(?:\s*[ap]m)?)',low)
            end=minutes(until[1]) if until else None
            if deadline is not None and duration:
                amount={'one':1,'two':2,'three':3,'four':4}.get(duration[1])
                if amount is None:amount=int(duration[1])
                end=deadline+amount*(60 if duration[2].startswith('hour') else 1)
            if end is not None:
                for n in affected:self.reopen_at[n]=end
            if re.search(r'repair|maintenance|fix|broken|leaking|burst pipe',low):
                for n in rooms:self.repairs[n]=(at,True)
            self.log(f'Blocked rooms: {sorted(affected)}; relocating affected occupants.')
        elif re.search(r'repair|maintenance|fix|broken|leak|burst pipe',low):
            for r in rooms:self.repairs[r]=(at,True)
        elif re.search(r'clean|dirty|housekeeping',low):
            for r in rooms:
                if r in self.rooms and not self.rooms[r].get('occupied_by'):self.dirty_since[r]=at-240;self.notice_clean[r]=minutes(t) or at+120
        else:self.log('Notice needs operator review; use override.json if required.')
    def events(self):
        for _ in range(5):
            d=self.api.call('events?after='+str(self.cursor))
            if not d: return
            rows=d.get('events',[])
            for e in rows:self.event(e)
            nxt=d.get('next',self.cursor)
            if nxt==self.cursor or not rows:return
            self.cursor=nxt
            if len(rows)<50:return
    def action(self,path,body):
        k=(path,str(body))
        if time.monotonic()-self.failures.get(k,-1000)<0.5:return False
        d=self.api.call(path,body)
        if d is None or d.get('ok') is False or d.get('success') is False or d.get('error'):
            self.failures[k]=time.monotonic();return False
        self.stats[path]+=1;self.log(f'OK {path} {body}');return True
    def room_of(self,bid):
        return next((n for n,r in self.rooms.items() if r.get('occupied_by')==bid),None)
    def assign(self,bid,r,move=False):
        n=r['room']; old=self.room_of(bid)
        if not self.action('assign',{'booking_id':bid,'room':n}):return False
        r['occupied_by']=bid;self.patch(bid,{'status':'in_house','room':n},self.now)
        self.waiting.pop(bid,None)
        if old and old!=n:
            self.rooms[old].update(occupied_by=None,clean=False,cleaner_inside=False)
            self.dirty_since[old]=self.now
        return True
    def allocate(self):
        for bid in list(self.waiting):
            if self.room_of(bid):self.waiting.pop(bid,None)
            elif self.now-self.waiting[bid]>=31:self.waiting.pop(bid,None);self.log(f'Arrival wait expires: {bid}')
        people=[self.bookings[bid] for bid in self.waiting if 'room_type' in self.bookings.get(bid,{})]
        # Most-deadline-sensitive first, then most constrained.
        people.sort(key=lambda b:(self.waiting[b['booking_id']]//10,len(preferences(b)[0]),-SIZE.get(b.get('room_type'),1)))
        upcoming=people+[b for b in self.bookings.values() if b.get('status') in ('expected','confirmed','booked','pending') and (minutes(b.get('arrival_time')) or 9999)<=self.now+600]
        for n in list(self.relocations):
            bid=self.rooms.get(n,{}).get('occupied_by')
            if not bid:self.relocations.discard(n);continue
            b=self.bookings.get(bid)
            if not b or 'room_type' not in b:continue
            r=choose_room(b,list(self.rooms.values()),upcoming,self.blocked)
            if r and self.assign(bid,r,True):self.relocations.discard(n)
        for b in people:
            r=choose_room(b,list(self.rooms.values()),upcoming,self.blocked)
            if r:
                floors,exact,desired=preferences(b)
                fully_matching=(r['floor'] in floors and (not exact or r['room']==exact) and SIZE.get(r['type'],0)>=desired)
                if not fully_matching and self.now-self.waiting[b['booking_id']]<15:
                    future=[x for x in self.rooms.values() if not x.get('occupied_by') and x['room'] not in self.blocked and x['floor'] in floors and (not exact or x['room']==exact) and SIZE.get(x['type'],0)>=desired and x.get('cleaner_inside')]
                    if future:continue
                self.assign(b['booking_id'],r)
    def clean(self):
        # Trust room snapshots and cleaning.finished. A missed finish is reconciled on refresh.
        slots=max(0,2-len(self.cleaning))
        dirty=[r for r in self.rooms.values() if not r.get('clean') and not r.get('occupied_by') and not r.get('cleaner_inside') and r['room'] not in self.cleaning]
        waiting=[self.bookings[b] for b in self.waiting if b in self.bookings]
        def rank(r):
            n=r['room']; urgency=self.now-self.dirty_since.get(n,self.now)
            candidate={**r,'clean':True}
            needed=sum(eligible(b,candidate,self.blocked) and r['floor'] in preferences(b)[0] for b in waiting)
            return (0 if n in self.notice_clean else 1,self.notice_clean.get(n,9999),-int(needed>0),-urgency,n)
        for r in sorted(dirty,key=rank)[:slots]:
            n=r['room']
            if self.action('clean',{'room':n}):self.cleaning[n]=self.now+30;r['cleaner_inside']=True
    def support(self, urgent_only=False):
        items=[]
        for mid,(at,d) in self.messages.items():
            topics,escalate,repair=classify(str(d.get('text','')))
            if not urgent_only or 'safety' in topics:
                items.append((at+(30 if 'safety' in topics else 120),mid,at,d,topics,escalate,repair))
        for _,mid,at,d,topics,escalate,repair in sorted(items):
            if repair:
                n=self.room_of(d.get('booking_id'))
                if n is not None and (not self.repair_active or self.repair_active[0]!=n):
                    old=self.repairs.get(n,(at,False));self.repairs[n]=(min(at,old[0]),old[1] or 'safety' in topics)
            # Brief review window for ordinary messages, comfortably below the two-hour SLA.
            # Safety messages bypass the window; repairs have already been queued above.
            if 'safety' not in topics and self.now-at<12:continue
            if self.action('reply',{'message_id':mid,'text':response(str(d.get('text','')),topics,repair),'topics':topics,'escalate':escalate}):
                self.replied.add(mid); self.messages.pop(mid,None)
    def repair(self):
        if self.repair_active and self.now>=self.repair_active[1]:self.repair_active=None
        if self.repair_active or not self.repairs:return
        n=min(self.repairs,key=lambda n:(not self.repairs[n][1],self.repairs[n][0]))
        if self.action('repair',{'room':n}):
            self.repair_active=(n,self.now+45);self.repairs.pop(n,None)
    def override(self):
        path=ROOT/'override.json'
        if not path.exists():return
        try:d=json.loads(path.read_text(encoding='utf-8'))
        except (OSError,ValueError):return
        for o in d.get('commands',[]):
            oid=o.get('id')
            if not oid or oid in self.override_seen:continue
            op=o.get('action'); room=o.get('room')
            if op=='block':self.blocked.add(room);self.relocations.add(room)
            elif op=='unblock':self.blocked.discard(room);self.relocations.discard(room)
            elif op=='repair':self.repairs[room]=(self.now,True)
            elif op=='clean':self.dirty_since[room]=self.now-240;self.notice_clean[room]=self.now+30
            elif op=='move':
                b=self.bookings.get(o.get('booking_id'));r=self.rooms.get(room)
                if not (b and r and eligible(b,r,self.blocked)):self.log(f'Unsafe override rejected: {oid}');continue
                if not self.assign(b['booking_id'],r,True):continue
            else:continue
            self.override_seen.add(oid);self.log(f'Override applied: {oid}')
    def save(self):
        # Do not save API credentials. Session data is private and ignored by Git.
        state={'cursor':self.cursor,'bookings':self.bookings,'overlays':self.overlays,
               'waiting':self.waiting,'messages':self.messages,'replied':list(self.replied),
               'repairs':self.repairs,'repair_active':self.repair_active,
               'dirty_since':self.dirty_since,'blocked':list(self.blocked),
               'notices':self.notices,'relocations':list(self.relocations),
               'notice_clean':self.notice_clean,'reopen_at':self.reopen_at,
               'seen':list(self.seen),'stats':dict(self.stats),'override_seen':list(self.override_seen)}
        tmp=self.checkpoint.with_suffix('.tmp')
        try:tmp.write_text(json.dumps(state,ensure_ascii=False),encoding='utf-8');tmp.replace(self.checkpoint)
        except OSError:self.log('Warning: could not save checkpoint.')
    def restore(self):
        d=json.loads(self.checkpoint.read_text(encoding='utf-8'))
        for key in ('cursor','bookings','overlays','waiting','messages','repair_active','notices'):
            if key in d:setattr(self,key,d[key])
        for key in ('repairs','dirty_since','notice_clean','reopen_at'):
            setattr(self,key,{int(k):v for k,v in d.get(key,{}).items()})
        for key in ('replied','blocked','relocations','seen','override_seen'):
            setattr(self,key,set(d.get(key,[])))
        self.stats=collections.Counter(d.get('stats',{}))
        self.log('Resumed checkpoint. Use --resume only for the SAME hotel day.')
    def run(self,resume=False):
        if resume:self.restore()
        status=self.api.call('status')
        if status and status.get('finished'):self.log('Day already finished. Start a practice day first.');return
        self.sync_rooms();self.report()
        while True:
            reload_policy()
            self.events()
            # Event-driven actions first. A report refresh must not delay arriving guests.
            for n,end in list(self.reopen_at.items()):
                if self.now>=end:
                    self.blocked.discard(n);self.relocations.discard(n);self.reopen_at.pop(n)
                    self.notice_clean.pop(n,None);self.log(f'Notice hold ended: room {n} can reopen.')
            self.override()
            self.support(urgent_only=True)
            unknown=any('room_type' not in self.bookings.get(b,{}) for b in self.waiting)
            if unknown:self.report()
            self.allocate()
            if self.waiting or self.relocations:
                if self.sync_rooms(): self.allocate()
            self.support();self.repair();self.clean()
            # Frequent room reconciliation; report is only a fallback because events are fresher.
            if self.now-self.last_rooms>=45:self.sync_rooms()
            if self.now-self.last_report>=180 and not self.waiting:self.report()
            if time.monotonic()-self.last_status>=12:
                self.last_status=time.monotonic();status=self.api.call('status')
                if status and status.get('finished'):
                    self.log('Day finished! '+json.dumps(dict(self.stats)));break
            if time.monotonic()-self.last_heartbeat>=15:
                self.last_heartbeat=time.monotonic();self.log(f'Heartbeat: waiting={len(self.waiting)} cleaning={len(self.cleaning)} repairs={len(self.repairs)} messages={len(self.messages)}')
            self.save()
            time.sleep(.35)

def main():
    p=argparse.ArgumentParser();p.add_argument('--key-file',type=Path);p.add_argument('--base',default=BASE);p.add_argument('--resume',action='store_true');p.add_argument('--check',action='store_true')
    args=p.parse_args()
    key=(args.key_file.read_text().strip() if args.key_file else os.getenv('HOTEL_API_KEY','').strip())
    if not key:key=getpass.getpass('Hotel API key (hidden): ').strip()
    if not key:sys.exit('No key supplied')
    try:
        api=Api(key,args.base)
        if args.check:
            result=api.call('status');print(json.dumps(result,indent=2) if result else 'Connection failed.');return
        Hotel(api).run(args.resume)
    except KeyboardInterrupt:print('Stopped by operator.')
    except RuntimeError as e:sys.exit(str(e))
if __name__=='__main__':main()
