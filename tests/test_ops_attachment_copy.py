"""Operating-script attachment migration is tested without Docker or real data."""
import os,subprocess
from pathlib import Path

ROOT=Path(__file__).resolve().parents[1]


def harness(tmp_path,fail_copy=False,task_files=True):
    src=tmp_path/'fictional-old';dst=tmp_path/'fictional-persistent';src.mkdir()
    for name in ('intake','new_type_uploads')+(('task_evidence',)if task_files else ()):
        (src/name).mkdir();(src/name/'fictional.bin').write_bytes(('FICTIONAL '+name).encode())
    envfile=tmp_path/'fictional.example';envfile.write_text('FILES_PATH='+str(dst)+'\n')
    log=tmp_path/'operations.txt'
    script=r'''
source ops/_common.sh --test
dc() {
  printf '%s\n' "$*" >> "$TASK_COPY_LOG"
  if [[ "$1" == exec && "$*" == */app/uploads/task_evidence* ]]; then
    # The app itself copies old task files, inside its own container.
    [[ "$TASK_COPY_FAIL" == no ]] || return 1
    python3 -c "$6" "$TASK_COPY_SOURCE/task_evidence" "$TASK_COPY_TARGET/task_evidence"
    return
  fi
  if [[ "$1" == exec ]]; then echo present; return 0; fi
  if [[ "$1" == cp ]]; then
    [[ "$TASK_COPY_FAIL" == no ]] || return 1
    local part="${2#app:/app/data/}"
    cp -a "$TASK_COPY_SOURCE/${part%/.}/." "$3"
    return
  fi
  [[ "$1" == up ]]
}
prepare_attachment_backup
'''
    result=subprocess.run(['bash','-c',script],cwd=ROOT,env={**os.environ,'STUDIOOS_OPS_ENV_FILE':str(envfile),'TASK_COPY_LOG':str(log),'TASK_COPY_SOURCE':str(src),'TASK_COPY_TARGET':str(dst),'TASK_COPY_FAIL':'yes'if fail_copy else'no'},capture_output=True,text=True)
    return result,src,dst,log


def test_backup_preparation_preserves_all_attachment_trees_before_service_refresh(tmp_path):
    result,src,dst,log=harness(tmp_path)
    assert result.returncode==0,result.stdout+result.stderr
    for name in ('intake','new_type_uploads','task_evidence'):
        assert (dst/name/'fictional.bin').read_bytes()==(src/name/'fictional.bin').read_bytes()
    operations=log.read_text().splitlines()
    assert operations[-1]=='up -d --no-deps backup'
    assert sum(x.startswith('cp ')for x in operations)==2
    # Copied by the app, so new files in these folders can still be saved by it.
    assert '/app/uploads/task_evidence /app/files/task_evidence' in log.read_text()


def test_no_task_folder_is_made_from_outside_the_app(tmp_path):
    """A folder made by the update script would belong to another user, and task uploads would then fail."""
    result,src,dst,log=harness(tmp_path,task_files=False)
    assert result.returncode==0,result.stdout+result.stderr
    assert not (dst/'task_evidence').exists()


def test_backup_preparation_stops_if_a_legacy_copy_fails(tmp_path):
    result,src,dst,log=harness(tmp_path,True)
    assert result.returncode!=0
    assert 'Could not preserve legacy'in result.stderr
    assert not any(x.startswith('up ')for x in log.read_text().splitlines())
    assert (src/'intake'/'fictional.bin').read_bytes()==b'FICTIONAL intake'
