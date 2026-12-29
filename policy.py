"""Pure decision policies; no network access."""
import re
import unicodedata

SIZE = {'single': 1, 'double': 2, 'family': 3}
FLOORS = {'ground': 1, 'first': 1, 'second': 2, 'third': 3, 'fourth': 4,
          'one': 1, 'two': 2, 'three': 3, 'four': 4,
          '1': 1, '2': 2, '3': 3, '4': 4}

def minutes(value):
    if value is None: return None
    m = re.search(r'\b(\d{1,2}):([0-5]\d)\s*(am|pm)?', str(value), re.I)
    if not m: return None
    h, mi = int(m[1]), int(m[2]); ap = (m[3] or '').lower()
    if ap: h = h % 12 + (12 if ap == 'pm' else 0)
    return h * 60 + mi

def preferences(b):
    t = str(b.get('comment') or '').lower()
    permitted = set(range(1,5))
    if b.get('step_free'): permitted &= {1}
    explicit = False
    for word, n in FLOORS.items():
        w = re.escape(word)
        patterns = [rf'\bfloor\s+{w}\b', rf'\b{w}\s+floor\b', rf'\blevel\s+{w}\b']
        if any(re.search(p,t) for p in patterns):
            explicit = True
            if re.search(rf'(?:nothing|not|no)\s+(?:above|higher than)\s+(?:the\s+)?(?:floor\s+{w}|{w}\s+floor)',t):
                permitted &= set(range(1,n+1))
            elif re.search(rf'(?:at least|not below|no lower than|nothing below)\s+(?:the\s+)?(?:floor\s+{w}|{w}\s+floor)',t):
                permitted &= set(range(n,5))
            elif re.search(rf'(?:not|avoid|no|away from)\s+(?:the\s+)?(?:floor\s+{w}|{w}\s+floor)',t):
                permitted.discard(n)
            elif re.search(rf'(?:floor\s+{w}|{w}\s+floor)\s*(?:or\s+)?(?:higher|above|up|and above)',t):
                permitted &= set(range(n,5))
            elif re.search(rf'(?:floor\s+{w}|{w}\s+floor)\s*(?:or\s+)?(?:lower|below|down|and below)',t):
                permitted &= set(range(1,n+1))
            else: permitted &= {n}
            break
    if not explicit and not re.search(r"(?:don.t|do not|doesn.t|does not) mind (?:where|which|what)|any floor is fine|no preference",t):
        if re.search(r'ground level|no stairs|cannot (?:climb|use|manage) (?:the )?(?:stairs|a single step)|can.t (?:climb|use|manage) (?:the )?(?:stairs|a single step)|wheelchair|step.free|mobility issues|crutches|lowest floor',t):
            permitted &= {1}
        elif re.search(r'upper floor|high floor|higher floor|top floor|top half|upper half|above the street|away from (?:the )?street|street noise|quiet floor|bins and buses',t):
            permitted &= {4} if 'top floor' in t else {3,4}
        elif re.search(r'lower floor|low floor|bottom half|lower half|two lowest levels|two lowest floors|two lower levels|lowest two floors|lowest two levels|near reception|close to reception|few stairs',t):
            permitted &= {1,2}
    preferred_room = None
    x=re.search(r'\broom\s+([1-4]0[1-5])\b',t)
    if x and not re.search(r'avoid|not |no room',t): preferred_room=int(x[1])
    # Children alone do not impose an undocumented capacity constraint.
    desired = SIZE.get(str(b.get('room_type','single')).lower(),1)
    if re.search(r'\bfamily room\b|need a larger room|need extra space', t):
        desired=max(desired,3)
    elif re.search(r'bigger bed|larger bed|double bed|two beds|separate beds|(?:sister|brother|partner|friend|wife|husband) is joining|booked for one but|partner got (?:the )?days off|(?:partner|wife|husband|friend) (?:will|can) (?:also )?join', t):
        desired=max(desired,2)
    return permitted, preferred_room, desired

def eligible(b,r,blocked=()):
    return (r.get('room') not in blocked and not r.get('occupied_by') and r.get('clean')
            and not r.get('cleaner_inside') and
            SIZE.get(r.get('type'),0)>=SIZE.get(b.get('room_type'),1)
            and (not b.get('step_free') or r.get('floor')==1))

def rank(b,r,others=(),rooms=(),blocked=()):
    floors, exact, desired=preferences(b)
    room_no=r['room']; floor=r['floor']; size=SIZE.get(r['type'],1)
    penalties=(1000*(floor not in floors)+700*(exact is not None and room_no!=exact)
               +500*(size<desired)+10*max(0,size-SIZE.get(b.get('room_type'),1)))
    # Keep scarce accessible rooms and unrestricted large rooms for later guests.
    if floor==1 and not b.get('step_free') and len(floors)>1:
        penalties+=18
    for o in others:
        if o.get('booking_id')==b.get('booking_id'): continue
        of, ex, ds=preferences(o)
        if not eligible(o,r,blocked) or floor not in of or (ex and ex!=room_no) or size<ds: continue
        choices=sum(eligible(o,x,blocked) and x['floor'] in of and
                    (not ex or ex==x['room']) and SIZE.get(x['type'],0)>=ds
                    for x in rooms)
        if choices<=1: penalties+=150
        elif choices<=3: penalties+=15/choices
    return (penalties,room_no)

def candidate_rooms(b,rooms,blocked=()):
    available=[r for r in rooms if eligible(b,r,blocked)]
    t=str(b.get('comment') or '').lower()
    if re.search(r'wheelchair|step.free|cannot (?:climb|use|manage) (?:the )?(?:stairs|a single step)|can.t (?:climb|use|manage) (?:the )?(?:stairs|a single step)|no stairs|mobility issues|crutches',t):
        available=[r for r in available if r['floor']==1]
    excluded={int(n) for n in re.findall(r'(?:avoid|not|no)\s+(?:the\s+)?room\s+([1-4]0[1-5])',t)}
    return [r for r in available if r['room'] not in excluded]

def match_capacity(guests,rooms,blocked=()):
    """Maximum feasible future check-ins using only currently clean free rooms."""
    owners={}
    choices=[candidate_rooms(b,rooms,blocked) for b in guests]
    def augment(i,seen):
        for r in choices[i]:
            n=r['room']
            if n in seen:continue
            seen.add(n)
            if n not in owners or augment(owners[n],seen):
                owners[n]=i
                return True
        return False
    return sum(augment(i,set()) for i in range(len(choices)))

def choose_room(b,rooms,others=(),blocked=()):
    available=candidate_rooms(b,rooms,blocked)
    future=[x for x in others if x.get('booking_id') != b.get('booking_id')]
    def score(r):
        remaining=[x for x in rooms if x['room']!=r['room']]
        # Preserve mandatory future room capacity before optional upgrades/preferences.
        return (-match_capacity(future,remaining,blocked), rank(b,r,others,rooms,blocked))
    return min(available,key=score,default=None)

def normalize(text):
    return ''.join(c for c in unicodedata.normalize('NFKD',text.lower()) if not unicodedata.combining(c))

# Additional language phrases; normalized accents make matching robust.
LANGUAGE_PATTERNS = {
 'room_problem': r'\b(ducha|grifo|inodoro|bano|habitacion sucia|aire acondicionado|agua caliente|douche|robinet|toilettes|chambre sale|chauffage|eau chaude|dusche|wasserhahn|heizung|warmwasser|doccia|rubinetto|bagno|acqua calda|chuveiro|torneira|agua quente)\b|房间|空调|淋浴|热水|シャワー|エアコン|暖房|कमरा|पानी|குளியல்|அறை',
 'repair': r'\b(no funciona|no hay agua|muy poca agua|arreglar\w*|averiad\w*|rot[oa]|ne fonctionne pas|en panne|fuite|pas d.eau chaude|reparer|kaputt|funktioniert nicht|kein warmwasser|reparieren|non funziona|rotto|perdita|nao funciona|consertar|quebrado)\b|坏了|不能用|漏水|故障|壊れ|お湯が出ない|नहीं चल|வேலை செய்யவில்லை',
 'noise': r'\b(ruido|ruidos[oa]|bruit|bruyant|laerm|larm|laut|rumore|barulho)\b|噪音|太吵|うるさい|शोर|சத்தம்',
 'refund': r'\b(reembolso|devolucion|devolver.*dinero|remboursement|rembourser|ruckerstattung|erstattung|geld zuruck|rimborso|refundar|estorno)\b|退款|返金|पैसे वापस|பணம் திரும்ப',
 'safety': r'\b(incendio|fuego|humo|peligro|peligroso|herid[oa]|incendie|fumee|danger|blessure|feuer|rauch|gefahr|verletzung|fumo|pericolo|ferito|fumaca|perigo)\b|着火|火灾|危险|危険|火事|आग|தீ',
 'lost_property':r'\b(perdi|perdido|olvide|perdu|oublie|verloren|vergessen|perso|dimenticato|esqueci)\b|丢了|忘れ物|खो गया',
 'late_arrival':r'\b(llegare tarde|llegamos tarde|arriverai tard|arrivons tard|spater ankommen|arriveremo tardi|chegar tarde)\b|晚到|到着が遅',
 'early_checkin':r'\b(llegaremos temprano|llegar antes|arriver plus tot|fruher einchecken|arrivare prima|chegar cedo)\b|提前入住|早くチェックイン',
 'question': r'\b(a que hora|donde esta|cuanto cuesta|quelle heure|ou se trouve|wie viel|wann|a che ora|dove si trova|que horas)\b|几点|どこ|何時'
}

def classify(text):
    t=normalize(text)
    topics=[]
    def matches(p): return bool(re.search(p,t,re.I))
    safety=matches(r'\b(fire|smoke|sparks?|electric shock|electrocut\w*|gas leak|flood\w*|bleed\w*|injur\w*|unsafe|danger\w*|hurt|ambulance|medical emergency|threat\w*|assault\w*|broken glass|exposed wire|carbon monoxide|ceiling.*(?:leak|water|fall)|water.*ceiling|slip hazard|slip\w*|fall\w*|water on (?:the )?floor|scald\w*|burn\w*|trapped|locked (?:in|inside)|someone.*(?:break|trying).*door)\b')
    refund=matches(r'\b(refund\w*|money back|reimburse\w*|compensation|compensate|chargeback|discount|waive|return.*(?:money|payment|amount)|(?:money|payment|amount|charge).*\breturn(?:ed)?\b|pay (?:me|us) back|credit (?:my|our) (?:card|account)|free of charge|full credit)\b')
    # Distinguish a request here from historical and explicitly negated mentions.
    if refund:
        rt=re.sub(r"\b(?:not|no|don.t|do not|never) (?:want|need|ask for|request|expect|asking for|requesting)(?:ing)? (?:a |any )?(?:refund|compensation|money back)\b|\bno refund (?:needed|required|necessary)\b",'',t)
        rt=re.sub(r"\brefund(?:s|ed)? from (?:my|our|the) (?:last|previous|other) hotel\b|\brefund(?:s)? (?:came through|was received|already received|already issued|was processed|has been processed)\b",'',rt)
        refund=bool(re.search(r'\b(refund\w*|money back|reimburse\w*|compensation|compensate|chargeback|discount|waive|return.*(?:money|payment|amount)|(?:money|payment|amount|charge).*\breturn(?:ed)?\b|pay (?:me|us) back|credit (?:my|our) (?:card|account)|free of charge|full credit)\b',rt))
    noise=matches(r'\b(nois\w*|loud\w*|shout\w*|music|bass|party|banging|disturb\w*|can.t sleep|cannot sleep|woken|wakes? (?:me|us|my|our)|keeps? (?:me|us|my|our).*awake)\b')
    late=matches(r'\b(late (?:arrival|check.in)|arriv\w*.*(?:late|after midnight|after \d|tonight)|check.in.*(?:late|after midnight|after \d)|delay\w*.*(?:train|flight|arrival)|(?:train|flight).*delay\w*|(?:arriv\w*|reach|check.in|get there).*(?:later than planned|later than expected|running late)|running late|(?:be|get there|arrive|reach) (?:a bit |a little |much |slightly |somewhat )?later than (?:we|i|planned|expected)|later than (?:we|i) (?:said|planned|expected)|don.t give (?:our|my) room away|won.t make.*(?:time|check.in))\b')
    early=matches(r'\b(early (?:arrival|check.in)|check.in.*(?:early|sooner|earlier)|arriv\w*.*(?:early|sooner|earlier)|room.*(?:before.*check.in|sooner than planned|earlier than planned|before.*planned)|already in town.*(?:room|check.in)|get into (?:the |our )?room.*(?:sooner|earlier)|check.in.*(?:before|ahead of) (?:the |our )?(?:scheduled|planned|normal))\b')
    lost=matches(r'\b(lost|left behind|forgot\w*|missing|left my|left our|found my|lost property)\b') and not matches(r'lost (?:power|electricity|water|access)')
    room=matches(r'\b(broken|not work\w*|doesn.t work|isn.t work\w*|won.t work|stopped work\w*|fault\w*|leak\w*|clog\w*|block\w*|no hot water|no water|no power|no heating|no electricity|not flush\w*|won.t flush|won.t turn|won.t open|won.t close|can.t open|can.t lock|cannot open|cannot lock|air condition\w*|\bac\b|heater|heating|thermostat|unit on the wall|blows? (?:warm|hot|cold) air|blowing (?:warm|hot|cold) air|like an oven|like a freezer|shower|toilet|tap|socket|light\w*|television|\btv\b|wifi|wi.fi|door|lock|window|fridge|dirty|stain\w*|towel\w*|toilet paper|toilet roll|soap|bedding|bed sheet|pillow|smell\w*|mould|mold)\b')
    if noise and matches(r'next door|neighbo[u]?r|other guests') and not matches(r'broken|not work|leak|dirty|fault|won.t|damage'):room=False
    if matches(r'bathroom.*(?:dirty|not what|smell|broken|unacceptable)'):room=True
    # Romanized Hindi and common descriptions of a failed door lock.
    hindi_lock=matches(r'\b(?:darwaza|darwaze|kamre).*\b(?:lock|band)\b.*\b(?:nahi|nahin|nai)\b|\block\s+(?:nahi|nahin|nai)\s+ho')
    broken_lock=matches(r'\b(?:door|lock).*(?:won.t lock|doesn.t lock|can.t lock|cannot lock|not locking|lock is broken|lock doesn.t work)|\b(?:can.t|cannot) (?:lock|secure) (?:my |our |the )?(?:room|door)\b')
    room=room or hindi_lock or broken_lock
    safety=safety or hindi_lock or broken_lock
    repair=room and matches(r'broken|not work|doesn.t work|isn.t work|won.t|stopped|fault|leak|clog|block|no (?:hot water|water|power|heating|electricity)|not flush|cannot (?:open|lock|close)|can.t (?:open|lock|close)|drip|spark\w*|burn(?:ing|t)? smell|smell\w* of burn|smoke|exposed wire|electric shock|flood|crack|loose|jam|cold (?:water|room)|(?:too hot|too cold)|unit on the wall.*(?:blows?|blowing)|blows? (?:warm|hot|cold) air|blowing (?:warm|hot|cold) air|like an oven|like a freezer|needs? (?:to be )?fix(?:ed|ing)|(?:heater|heating|shower|toilet|tap|lock|air condition\w*|\bac\b).*\bfixed\b|keeps (?:turning|switching|running|dripping|leaking)')
    repair=repair or hindi_lock or broken_lock
    multilingual={k:bool(re.search(p,t,re.I)) for k,p in LANGUAGE_PATTERNS.items()}
    safety=safety or multilingual['safety']
    refund=refund or multilingual['refund']
    noise=noise or multilingual['noise']
    late=late or multilingual['late_arrival']
    early=early or multilingual['early_checkin']
    lost=lost or multilingual['lost_property']
    if matches(r'(?:wifi|wi.fi) password') and not repair: room=False
    room=room or multilingual['room_problem'] or multilingual['repair']
    repair=repair or multilingual['repair']
    # A noise complaint about other guests is not in itself a repair.
    for name,val in [('room_problem',room),('noise',noise),('late_arrival',late),('early_checkin',early),('refund',refund),('lost_property',lost),('safety',safety)]:
        if val: topics.append(name)
    if not topics or multilingual['question'] or matches(r'\b(what time|where (?:is|can)|is there (?:a |an |any |some )?|are there (?:any |some )?|do you (?:have|know|offer|serve)|(?:can|could) you (?:tell|recommend)|how (?:much|do|can|far|long)|(?:breakfast|parking|restaurant).*(?:time|finish|start|open|close|cost|price|available|where)|(?:time|finish|start|open|close|cost|price|available|where).*(?:breakfast|parking|restaurant)|check.out time|directions|wifi password|wi.fi password)\b'):
        topics.append('question')
    return topics, safety or refund, repair

def response(text,topics,repair=False):
    t=text.lower(); parts=[]
    if 'safety' in topics:
        if re.search(r'socket|electric|spark|smoke|burning',t):parts.append('Please stop using the affected electrical equipment and do not touch it.')
        parts.append("I'm sorry; your safety comes first. Please keep away from the hazard and move to a safe place. If there is immediate danger, contact local emergency services. I'm escalating this to the manager now.")
    if 'room_problem' in topics:
        parts.append("I'm sorry about the problem in your room. " + ("I am requesting a maintenance inspection as a priority." if repair else "I will flag the issue for the hotel team to address."))
    if 'noise' in topics: parts.append("I'm sorry the noise is disturbing you. We'll follow this up with the hotel team; please let us know if it continues.")
    if 'late_arrival' in topics: parts.append("Thank you for telling us about your late arrival. We'll note your updated plans; please message us if your arrival time changes.")
    if 'early_checkin' in topics: parts.append("Thanks for letting us know. We'll check whether a suitable clean room is available when you arrive. Early check-in depends on availability.")
    if 'refund' in topics: parts.append("I understand your concern and will escalate your request to the manager for review. Only the manager can decide on a refund or compensation.")
    if 'lost_property' in topics: parts.append("I'm sorry you've lost something. Please confirm the item and where you last saw it so the team can check lost property.")
    if 'question' in topics:
        if re.search(r'\b(?:card|cash|payment|pay at|pay by)\b',t):
            parts.append("Thanks for checking. I don't have confirmed information on which payment methods we accept at the desk, so please confirm with reception before you arrive.")
        elif re.search(r'\b(?:chemist|pharmacy|drugstore)\b',t):
            parts.append("For the pharmacy question, please ask reception to confirm the nearest open pharmacy; I don't have verified local opening times.")
        elif re.search(r'\b(?:friday|saturday|sunday|monday|tuesday|wednesday|thursday|stay longer|extra night)\b',t):
            parts.append("We'd be happy to check availability for an extension. Please confirm your intended departure date so reception can verify the booking.")
        else:
            parts.append("Thank you for your question. I don't have confirmed information about that service, so I'll ask the hotel team to verify it rather than give you incorrect details.")
    return ' '.join(parts) or "Thank you for letting us know. We'll follow up."
