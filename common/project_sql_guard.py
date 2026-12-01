"""Restricted SQL surface for the isolated durable-commit prototype."""
import re


def tokens(statement):
    """Read PostgreSQL quotes/comments without treating their contents as SQL."""
    result, index, depth = [], 0, 0
    while index < len(statement):
        char = statement[index]
        if statement.startswith('--',index):
            end = statement.find('\n',index)
            index = len(statement) if end < 0 else end+1
        elif statement.startswith('/*',index):
            index += 2
            depth = 1
            while index < len(statement) and depth:
                if statement.startswith('/*',index): depth+=1; index+=2
                elif statement.startswith('*/',index): depth-=1; index+=2
                else: index+=1
            if depth: raise ValueError('Unterminated SQL comment')
        elif char in ("'", '"'):
            quote, escaped = char, char == "'" and index > 0 and statement[index-1] in 'eE'
            quoted_start = index
            index += 1
            while index < len(statement):
                if escaped and statement[index] == '\\': index+=2
                elif statement[index] == quote:
                    index+=1
                    if index < len(statement) and statement[index] == quote: index+=1
                    else: break
                else: index+=1
            else: raise ValueError('Unterminated SQL quote')
            result.append(statement[quoted_start+1:index-1].replace('""','"').upper()
                          if quote == '"' else '<quoted>')
        elif char == '$' and (match := re.match(r'\$(?:[A-Za-z_][A-Za-z_0-9]*)?\$',statement[index:])):
            delimiter = match.group()
            end = statement.find(delimiter,index+len(delimiter))
            if end < 0: raise ValueError('Unterminated SQL dollar quote')
            index = end+len(delimiter)
            result.append('<quoted>')
        elif char == ';': result.append(';'); index+=1
        elif char.isalpha() or char == '_':
            match = re.match(r'[A-Za-z_][A-Za-z_0-9$]*',statement[index:])
            if match is None: raise ValueError('Unsupported SQL token')
            result.append(match.group().upper()); index+=len(match.group())
        else: index+=1
    return result


def validate(statement):
    words = tokens(statement)
    if words and words[-1] == ';': words.pop()
    if not words or ';' in words:
        raise ValueError('Exactly one SQL statement is required')
    # Savepoints are ordinary PostgreSQL subtransactions. They never commit or
    # publish a transaction, and rolled-back capture rows disappear with them.
    # Restrict names to simple identifiers; full transaction control stays blocked.
    savepoint = re.fullmatch(
        r'\s*(?:SAVEPOINT|RELEASE(?:\s+SAVEPOINT)?|ROLLBACK\s+TO(?:\s+SAVEPOINT)?)'
        r'\s+[A-Za-z_][A-Za-z_0-9]*\s*;?\s*', statement, re.IGNORECASE)
    if savepoint:
        return
    if words[0] not in ('SELECT','WITH','INSERT','UPDATE','DELETE','SET'):
        raise ValueError('SQL transaction control, DDL and alternate write routes are unsupported')
    if any(w in words for w in ('PROJECT_R2_INTERNAL','SET_CONFIG','SESSION_REPLICATION_ROLE')):
        raise ValueError('SQL cannot bypass project durability controls')
    if words[0] == 'SET' and (len(words)<3 or words[1] != 'LOCAL'
                             or words[2] not in ('STATEMENT_TIMEOUT','LOCK_TIMEOUT')):
        raise ValueError('Only transaction-local statement/lock timeout settings are allowed')
