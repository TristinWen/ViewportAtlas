"""Offline UI discovery. Does not start Unity or capture screenshots."""
import argparse
from adapters import workspace
from duo import save
from edit_preview import update_report
from settings import options

def scan():
    args=options(argparse.ArgumentParser(description=__doc__))
    adapter,base,rules=workspace(args)
    rows=adapter.scan(rules)
    page=adapter.build(rows)
    save(base/'edit_manifest.json',rows)
    update_report([],[],page,base)
    print('Manifest:',len(rows),'entries')

if __name__=='__main__':
    scan()
