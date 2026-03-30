"""
Import schedule from Excel into event_data.json
Run once: python import_excel.py your_file.xlsx
"""
import sys, json, os
import pandas as pd

def detect_type(title_raw):
    t = title_raw.lower().strip()
    if t == 'comments': return 'comments'
    if t == 'anons': return 'anons'
    if 'video' in t or 'wideo' in t: return 'video'
    breaks = ['welcome','nahar','course','lottery','lotereya','cekilsik',
              'arakesme','namaz','tort kesmek','sylaglandyrma','tans',
              'gurlemek','soz bermek']
    for b in breaks:
        if b in t: return 'break'
    return 'speech'

def build_title(title_raw, col3, seg_type):
    title = title_raw.strip()
    if seg_type == 'comments' and pd.notna(col3):
        name = str(col3).strip()
        title = f"Teswirler — {name}"
    elif seg_type == 'anons':
        title = "Anons"
    else:
        if title and title[0].islower():
            title = title[0].upper() + title[1:]
    return title

def main():
    if len(sys.argv) < 2:
        candidates = [f for f in os.listdir('.') if f.endswith('.xlsx')]
        if candidates:
            xlsx = candidates[0]
        else:
            print("Usage: python import_excel.py <filename.xlsx>")
            sys.exit(1)
    else:
        xlsx = sys.argv[1]

    if not os.path.exists(xlsx):
        print(f"File not found: {xlsx}")
        sys.exit(1)

    df = pd.read_excel(xlsx, header=None)
    schedule = []
    start_h, start_m = 14, 0
    first_time_parsed = False

    for i, row in df.iterrows():
        time_val = row[0]
        title_raw = row[1]
        dur = row[2]

        if pd.isna(title_raw) or pd.isna(dur):
            continue

        title_raw = str(title_raw).strip()
        try:
            dur = int(float(dur))
        except (ValueError, TypeError):
            continue
        if dur <= 0:
            continue

        col3 = row[3] if len(row) > 3 else None

        seg_type = detect_type(title_raw)
        title = build_title(title_raw, col3, seg_type)

        # Extract commenter name for comments type
        commenter = ""
        if seg_type == 'comments' and pd.notna(col3):
            commenter = str(col3).strip()

        # Extract start time from first segment
        if not first_time_parsed and pd.notna(time_val):
            try:
                if hasattr(time_val, 'hour'):
                    start_h = time_val.hour
                    start_m = time_val.minute
                else:
                    parts = str(time_val).split(':')
                    start_h = int(parts[0])
                    start_m = int(parts[1])
                first_time_parsed = True
            except: pass

        sid = f"s{len(schedule)+1}"
        seg = {"id":sid, "title":title, "dur":dur, "type":seg_type}
        if commenter:
            seg["commenter"] = commenter
        schedule.append(seg)

    if not schedule:
        print("No segments found!")
        sys.exit(1)

    total_min = sum(s['dur'] for s in schedule)
    speeches = [s for s in schedule if s['type'] == 'speech']
    end_h = (start_h * 60 + start_m + total_min) // 60
    end_m = (start_h * 60 + start_m + total_min) % 60

    data = {
        "schedule": schedule,
        "state": {"currentIdx":-1,"status":"idle","startedAt":None,"elapsed":0,"ver":0},
        "settings": {"autoAdvance":False,"startH":start_h,"startM":start_m}
    }

    with open("event_data.json", 'w', encoding='utf-8') as f:
        json.dump(data, f, ensure_ascii=False, indent=2)

    print(f"""
 ══════════════════════════════════════════════
   Excel imported successfully!
 ══════════════════════════════════════════════
  Source:     {xlsx}
  Segments:   {len(schedule)}
  Speeches:   {len(speeches)}
  Start:      {start_h:02d}:{start_m:02d}
  End:        {end_h:02d}:{end_m:02d}
  Total:      {total_min} min ({total_min//60}h {total_min%60}m)
  Saved to:   event_data.json
""")
    for t in ['speech','comments','anons','video','break']:
        items = [s for s in schedule if s['type'] == t]
        if items:
            total = sum(s['dur'] for s in items)
            print(f"    {t:10s}  {len(items):3d} segments  {total:4d} min")

    # Show commenters found
    commenters = set(s.get('commenter','') for s in schedule if s.get('commenter'))
    if commenters:
        print(f"\n  Commenters: {', '.join(sorted(commenters))}")

    print(f"\n  First 15 segments:")
    for i, s in enumerate(schedule[:15]):
        c = f" [{s['commenter']}]" if s.get('commenter') else ""
        print(f"    {i+1:2d}. [{s['type']:8s}] {s['title'][:45]:45s} {s['dur']:3d}m{c}")
    if len(schedule) > 15:
        print(f"    ... and {len(schedule)-15} more")

if __name__ == '__main__':
    main()
