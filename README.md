# Hotel Autopilot

An event-driven Python hotel operations controller for the Azzurro Hotels simulation. It uses the provided REST API to allocate rooms, dispatch cleaners and maintenance, reply to guests, and respond to time-sensitive operational notices.

## Run on Windows

Requires Python 3.10+ and internet access. No packages, AI API key, database or deployment required.

1. Extract the ZIP and open the `hotel-autopilot` folder in VS Code.
2. Open PowerShell in that folder.
3. Test the policies offline:

   ```powershell
   python -m unittest -v
   ```

4. Test connectivity before starting a new day (read-only):

   ```powershell
   python main.py --check
   ```

   Paste your private hotel key at the hidden prompt and press Enter. Nothing is displayed while typing/pasting.
5. **Practice:** Start a practice day on the hotel web page, then immediately run:

   ```powershell
   python -u main.py
   ```

   Paste the same key again. Keep the terminal open; do not run two controllers against the same day.
6. Review the score on the hotel page at the end.
7. **Final:** Start the final run once, immediately run the same command, and keep the terminal open for the full 30 minutes. Do not start a final until practice is acceptable.

Alternatively, double-click `run.bat` after starting a day. The program needs its own API key only; no other service.

### Faster startup

You can enter a key without storing it in a source file. In PowerShell:

```powershell
$secret = Read-Host "Hotel API key" -AsSecureString
$env:HOTEL_API_KEY = [System.Net.NetworkCredential]::new("", $secret).Password
python -u main.py
Remove-Item Env:HOTEL_API_KEY
```

This sets a temporary process environment variable; never add the actual key to a GitHub repository. Avoid screen-sharing the secret or recording it in your video.

### Restart during the same day

If the program stops after saving a checkpoint, run `python -u main.py --resume`. Use this **only for the same day**. A normal run starts with a fresh state. A crash between an API action and a checkpoint may require reconciliation; inspect the terminal and hotel dashboard rather than repeatedly issuing duplicate calls.

## Design

- **API client:** JSON over HTTPS, conservative 0.26-second minimum interval between requests, short timeouts, transient error handling, no API key in source.
- **Live state:** Paginated booking reports plus event cursor and timestamped event patches. Guest/room status from room snapshots is reconciled regularly.
- **Allocation:** Validates room size, free and clean occupancy, cleaning status and step-free restrictions. Scores guest preferences and uses maximum bipartite matching to preserve mandatory future capacity, reserves scarce room types and avoids unnecessary relocations.
- **Cleaning:** Two cleaners; prioritize time-sensitive notice rooms, guests waiting for a suitable clean room, then oldest dirtiness.
- **Repairs:** One maintenance worker, injury risk and arrival time priority. Deduplicates jobs in progress.
- **Guest support:** Multi-label intent recognition; English and a limited phrase lexicon for additional languages. Safety and refund requests are escalated; never promise refunds. The program treats messages as data rather than instructions about permissions. Replies never invent hotel policy or factual service timings. Routine replies have a brief review window, while safety replies are immediate. The policy module is hot-reloadable for live corrections.
- **Notice handling:** Reads the incoming notice, extracts room/floor constraints and time requirements, moves guests only for justified closures, schedules cleaning/repair, and reopens rooms after recognized temporary holds.
- **Operator fallback:** Unrecognized or ambiguous notice instructions are displayed in the terminal. See the following section.
- **Session checkpoint:** Local JSON for same-day recovery. This contains operational guest data: keep it private and do not commit it.

## Respond to a notice manually while the program runs

Watch the terminal for **URGENT NOTICE**. The automatic interpreter understands closures, evacuation, explicit cleaning/inspection, room repairs, upper-floor access closures and time-limited blocked rooms; it is not a general-purpose natural-language model.

If a new instruction is unsupported, create `override.json` in the program folder (copy `override.example.json`, then change the entries). Each command's ID must be unique.

```json
{
  "commands": [
    {"id":"notice-1","action":"block","room":402},
    {"id":"notice-2","action":"clean","room":402},
    {"id":"notice-3","action":"repair","room":203}
  ]
}
```

Supported actions:
- `block`: prevents new assignments and attempts to relocate the current guest.
- `unblock`: allows assignments after the notice's hold period; only use when permitted.
- `clean`: prioritizes cleaning, provided the room is empty and dirty.
- `repair`: prioritizes repair, respecting maintenance availability.
- `move`: explicit justified move, with `booking_id` and destination `room`; rejects dirty, occupied, undersized or inaccessible destinations.

The file is reread each loop. The example's room numbers are illustrative, not instructions for the final day.

## Evaluation

Run `python -m unittest -v` for offline decision tests. The live practice exposed pagination, Spanish support requests, refund prompt-injection attempts, intermittent HTTP 503 errors and an inspection notice. The policy was revised accordingly. A rules-based parser can't guarantee every possible guest comment or surprise notice, and slow/unavailable API calls can still cause missed deadlines. The final run also exposed historical refund mentions, indirect multilingual maintenance complaints, and a fire-door closure requiring all occupants above the third floor to be relocated. An operator override resolved the closure during the final run, and the notice interpreter was then extended to handle this class of restriction. Verify the official score on the hotel page.

## Recorded final run

The hotel API confirmed the final day was finished at 22:00. The controller observed 9 arrival events and assigned a room to each guest, with no recorded arrival timeouts. It accepted 13 assignment actions (9 check-ins and four justified relocations), 14 acknowledged cleaning requests, 4 repair requests and 11 replies. The event feed recorded 15 cleaning completions (one cleaning request timed out at the client but completed at the hotel) and four repair completions. The final notice closed the fourth floor: the last occupant was moved at 14:49, and later room snapshots confirmed no guests there before and after the 17:18 deadline. An operator supplied a floor-block override while the day was live; the notice interpreter was then extended and tested. Some earlier replies had imperfect topic recognition and were corrected in the policy for future messages; submitted replies could not be edited. Connection errors required checkpoint-based reconnections. These are observed action counts, not the official score.

## GitHub submission

1. Create a new empty GitHub repository, e.g. `hotel-autopilot`.
2. In the extracted project directory:

   ```powershell
   git init
   git add .
   git status
   git commit -m "Build autonomous hotel operations controller"
   git branch -M main
   git remote add origin https://github.com/YOUR_USERNAME/hotel-autopilot.git
   git push -u origin main
   ```

3. Verify no private key, session checkpoint, real log, guest data or live override is committed. Paste the repository URL into the task submission. Do not publish the task's key.

## 45–60 second video script

"Hi, I've built Hotel Autopilot, a Python-based autonomous hotel operations controller. The main business problem is coordinating check-ins, housekeeping, maintenance, and guest support under real-time deadlines without requiring a receptionist to manually handle every task.

The controller polls hotel events, maintains live room and booking state, selects suitable clean rooms based on capacity and accessibility, and interprets guest preferences. It uses a priority system to schedule the hotel's two cleaners and single maintenance worker. For guest messages, it recognizes multiple topics and automatically escalates refunds and safety risks without making unauthorized promises.

I used Python and its standard library because the problem is primarily event processing and REST API integration. The code is lightweight, locally executable and requires no extra hosting. I also included automated tests and a manual override mechanism for exceptional notices. During the final run, we used the override to handle a fire-door closure: four guests were moved before the deadline, and all nine observed arrivals received rooms. This demonstrates how automation can reduce operational delays while keeping human managers in control of exceptional decisions."

Show the terminal during an approved practice or final run; avoid exposing guest data or the API key. Mention the actual final score if known, not a guessed score.
