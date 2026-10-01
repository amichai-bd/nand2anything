"""Expected-fatal acceptance needs build and named RTL witness evidence."""
import re


def witnesses(rule):
    """Validate an exact witness or a finite, nonduplicated alternative set."""
    alternatives = rule.get('any_of') if isinstance(rule, dict) and set(rule) == {'any_of'} else [rule]
    if not isinstance(alternatives, list) or not alternatives:
        raise ValueError('nonempty exact fatal alternatives required')
    seen = set()
    for item in alternatives:
        if (not isinstance(item, dict) or set(item) != {'file', 'hierarchy', 'message'}
                or any(not isinstance(value, str) or not value or '\n' in value for value in item.values())
                or '/' in item['file'] or '\\' in item['file']):
            raise ValueError('exact RTL fatal file/hierarchy/message required')
        identity = (item['file'], item['hierarchy'], item['message'])
        if identity in seen:
            raise ValueError('duplicate fatal alternative')
        seen.add(identity)
    return alternatives


def accepts(text, rule, *, compile_passed, test_failed, returncode,
            builder_failed, supervision_ok, timed_out=False, leftovers=False):
    alternatives = witnesses(rule)
    if (not compile_passed or not test_failed or not builder_failed or not supervision_ok or timed_out or leftovers
            or type(returncode) is not int or returncode in (0, 75, 124, 130)):
        return False
    lines = [line for line in text.splitlines() if '%Fatal' in line]
    if len(lines) != 1:
        return False
    witness = re.search(r'%Fatal: (?P<file>[^\s:]+):(?P<line>\d+): Assertion failed in (?P<hierarchy>[^:]+): (?P<message>.*)$', lines[0])
    if witness is None:
        return False
    errors = [line for line in text.splitlines() if '%Error' in line]
    if '%Warning' in text or len(errors) > 1:
        return False
    if errors:
        companion = re.fullmatch(r'%Error: (?P<file>[^\s:]+):(?P<line>\d+): Verilog \$stop', errors[0])
        if (companion is None or companion['file'].rsplit('/', 1)[-1] != witness['file'].rsplit('/', 1)[-1]
                or companion['line'] != witness['line']):
            return False
    return any(witness['file'].rsplit('/', 1)[-1] == item['file']
               and witness['hierarchy'].removeprefix('TOP.') == item['hierarchy']
               and witness['message'] == item['message'] for item in alternatives)
