from app.core.canonicalizer import canonicalize_entity, CANONICAL_TAXONOMY
import re

# Test the has_project_evidence logic from the test's data
test_chunk = 'OmniCommerce: Distributed backend built with Python and containerized with Docker.'

# Check Python
canon, cat = canonicalize_entity('Python')
print(f'Python canonical: {canon}, cat: {cat}')

# Check aliases
tax_entry = CANONICAL_TAXONOMY.get('Python')
if tax_entry:
    aliases = set([canon.lower()])
    for a in tax_entry['aliases']:
        aliases.add(a.lower())
    print(f'Python aliases: {aliases}')
    
    for a in aliases:
        pattern = r'\b' + re.escape(a) + r'\b'
        match = re.search(pattern, test_chunk.lower())
        print(f'  Alias "{a}": pattern={pattern}, match={bool(match)}')

# Check C++
canon, cat = canonicalize_entity('C++')
print(f'\nC++ canonical: {canon}, cat: {cat}')

tax_entry = CANONICAL_TAXONOMY.get('C++')
if tax_entry:
    aliases = set([canon.lower()])
    for a in tax_entry['aliases']:
        aliases.add(a.lower())
    print(f'C++ aliases: {aliases}')
    
    for a in aliases:
        pattern = r'\b' + re.escape(a) + r'\b'
        match = re.search(pattern, test_chunk.lower())
        print(f'  Alias "{a}": pattern={pattern}, match={bool(match)}')

# Check Docker
canon, cat = canonicalize_entity('Docker')
print(f'\nDocker canonical: {canon}, cat: {cat}')

tax_entry = CANONICAL_TAXONOMY.get('Docker')
if tax_entry:
    aliases = set([canon.lower()])
    for a in tax_entry['aliases']:
        aliases.add(a.lower())
    print(f'Docker aliases: {aliases}')
    
    for a in aliases:
        pattern = r'\b' + re.escape(a) + r'\b'
        match = re.search(pattern, test_chunk.lower())
        print(f'  Alias "{a}": pattern={pattern}, match={bool(match)}')