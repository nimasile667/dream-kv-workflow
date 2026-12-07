"""采集、去重并向上海时区的周批追加参考图。"""
import argparse
from contextlib import redirect_stdout
from datetime import date, datetime, timedelta, timezone
import io
import json
import sys
import tempfile
import uuid
from pathlib import Path
from types import SimpleNamespace

import collect
import engine

PER_ORIENTATION = engine.WEEKLY_PER_ORIENTATION
GOAL = 2 * PER_ORIENTATION
SHANGHAI = timezone(timedelta(hours=8), 'Asia/Shanghai')


def week_key(value):
    day = date.fromisoformat(value) if value else datetime.now(SHANGHAI).date()
    return (day - timedelta(days=day.weekday())).isoformat()


def progress(batch):
    with engine.db() as connection:
        row = connection.execute('SELECT closed FROM batches WHERE id=?',(batch,)).fetchone()
        counts = dict(engine.orientation_counts(connection,batch))
    return counts, bool(row and row['closed'])


def new_urls(candidates):
    if not isinstance(candidates, list) or not all(isinstance(r,dict) for r in candidates):
        raise ValueError('候选清单应为 JSON 对象数组')
    with engine.db() as connection:
        seen_urls = {r['image_key'] for r in connection.execute('SELECT image_key FROM items')}
    chosen = []
    duplicates = 0
    for row in candidates:
        url = row.get('image')
        key = url.partition('#')[0].strip() if isinstance(url,str) else ''
        if key and key in seen_urls:
            duplicates += 1
            continue
        if key:
            seen_urls.add(key)
        chosen.append(row)
    return chosen, duplicates


def run(input_file, week):
    batch='weekly-'+week
    engine.init()
    report={'batch':batch, 'requested':GOAL, 'added':0, 'duplicates':0, 'attempted':0, 'issues':[],
            'skippedOrientation':{'landscape':0,'portrait':0,'square':0}}
    status='partial'
    try:
        counts, closed = progress(batch)
        if not closed and counts['total'] < GOAL:
            # Read-only input; downloaded files live exclusively in TemporaryDirectory.
            candidates = collect.read(input_file)
            rows, report['duplicates'] = new_urls(candidates)
            pos=0
            while pos < len(rows):
                counts, closed = progress(batch)
                if closed or counts['total'] >= GOAL:
                    break
                attempt=rows[pos:pos+15]
                pos+=len(attempt)
                report['attempted']+=len(attempt)
                with tempfile.TemporaryDirectory(prefix='kv-review-week-') as created:
                    stage=Path(created).resolve()
                    chosen=stage/'chosen.json'
                    verified=stage/'verified'
                    collect.json_at(chosen,attempt)
                    with redirect_stdout(io.StringIO()):
                        collect.fetch_batch(chosen, verified)
                    report['issues'].extend(collect.read(verified/'fetch-issues.json'))
                    manifest=verified/'manifest.json'
                    if collect.read(manifest):
                        task=SimpleNamespace(batch=batch,title=week+' 每周游戏营销视觉参考',manifest=manifest,base_dir=verified,limit=GOAL)
                        result=engine.ingest(task)
                        report['added']+=result['added']
                        report['duplicates']+=result['duplicates']
                        report['issues'].extend(result['invalid'])
                        for direction, skipped in result['skippedOrientation'].items():
                            report['skippedOrientation'][direction]+=skipped
                    # No user-provided directory is passed to cleanup.
    except Exception as exc:
        status='failed'
        report['issues'].append({'error':str(exc)})
    counts,closed=progress(batch)
    missing_landscape=max(PER_ORIENTATION-counts['landscape'],0)
    missing_portrait=max(PER_ORIENTATION-counts['portrait'],0)
    met=(counts['landscape']==counts['portrait']==PER_ORIENTATION and counts['total']==GOAL)
    if status!='failed':
        if closed:
            status='closed'
        elif met:
            status='complete'
        elif counts['total']>=GOAL:
            status='unbalanced'
    report.update(counts, remaining=missing_landscape+missing_portrait, status=status,
                  missingLandscape=missing_landscape,missingPortrait=missing_portrait,quotaMet=met,
                  capacityRemaining=max(GOAL-counts['total'],0))
    if counts['total']>=GOAL and not met:
        report['reason']='批次容量已满，历史配比未达到横竖各 50；已有记录已保留。'
    stamp=datetime.now(SHANGHAI)
    fname=stamp.strftime('%Y%m%d_%H%M%S')+'_'+uuid.uuid4().hex[:8]+'.json'
    log=engine.safe_path(str(Path('采集记录')/batch/fname))
    report['finishedAt']=stamp.isoformat(timespec='seconds')
    report['report']=str(log)
    collect.json_at(log,report)
    return report


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--week',help='目标周内的 ISO 日期，省略时取上海当前周')
    parser.add_argument('--input',type=Path,required=True,help='只读候选 JSON 清单')
    opts=parser.parse_args()
    report=run(opts.input,week_key(opts.week))
    print(json.dumps(report,ensure_ascii=False,indent=2))
    return 1 if report['status']=='failed' else 0


if __name__=='__main__':
    if hasattr(sys.stdout,'reconfigure'):sys.stdout.reconfigure(encoding='utf-8')
    sys.exit(main())

