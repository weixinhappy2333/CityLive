"""Package current reviewable sources without requiring or making a Git commit."""
from pathlib import Path
import subprocess
from zipfile import ZipFile, ZIP_DEFLATED


def main():
    root=Path(__file__).resolve().parents[1]
    result=subprocess.check_output(['git','ls-files','--cached','--others','--exclude-standard','-z'],cwd=root)
    files=sorted(set(name.decode('utf-8') for name in result.split(b'\0') if name))
    output=root.parent/'citylive-backend-source.zip'
    with ZipFile(output,'w',ZIP_DEFLATED) as archive:
        for name in files:
            path=root/name
            if not path.is_file():continue
            if name in {'.env','DEMO_ACCESS.md'} or name.startswith(('runtime/','.venv/','frontend/node_modules/','data/')):
                raise RuntimeError('Refusing to package private/runtime path: '+name)
            archive.write(path,'citylive/'+name)
    with ZipFile(output) as archive:
        assert archive.testzip() is None
        assert 'citylive/app/commerce.py' in archive.namelist()
    print('Current source package (no new Git commit): '+str(output))


if __name__=='__main__':main()
