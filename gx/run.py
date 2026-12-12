"""Run the production ranking locally with no service, account, model or corpus."""
import argparse
import json
from pathlib import Path
import sys

from gateway_contract import MAX_REQUEST_BYTES, parse_request

sys.path.insert(0, str(Path(__file__).resolve().parent / 'src'))
import universal_backend as gx


def rank(raw):
    request = parse_request(raw)
    natal, timeline = gx.calculate_rows(gx.inputs(request), {})
    return {'algorithm_version': gx.VERSION, 'source_mode': 'offline_specification_only',
            'natal': natal, 'timeline': timeline}


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('request', help='path to a UTF-8 JSON request, or - for stdin')
    args = parser.parse_args()
    try:
        if args.request == '-':
            raw = sys.stdin.buffer.read(MAX_REQUEST_BYTES + 1)
        else:
            with open(args.request, 'rb') as stream:
                raw = stream.read(MAX_REQUEST_BYTES + 1)
        print(json.dumps(rank(raw), ensure_ascii=False, indent=2))
    except (OSError, ValueError) as exc:
        parser.exit(2, f'输入错误：{exc}\n')
