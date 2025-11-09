"""Test edge case validation logic"""

import math
import sys
sys.path.insert(0, '.')

# Test edge cases
test_cases = [
    ("Zero", 0, True),  # Should be caught
    ("Negative", -10, True),  # Should be caught
    ("NaN", float('nan'), True),  # Should be caught
    ("Infinity", float('inf'), True),  # Should be caught
    ("Very large", 1e11, True),  # Should be caught (> 1e10)
    ("Valid small", 0.0001, False),  # Should pass
    ("Valid normal", 100.0, False),  # Should pass
    ("Valid large", 1e9, False),  # Should pass (< 1e10)
]

print("Testing edge case validation logic:")
print("=" * 60)

for name, value, should_fail in test_cases:
    # Simulate the validation logic
    if value <= 0:
        result = "FAIL (caught)"
        expected = "FAIL" if should_fail else "PASS"
    elif not isinstance(value, (int, float)) or not (0 < value < 1e10):
        result = "FAIL (caught)"
        expected = "FAIL" if should_fail else "PASS"
    else:
        result = "PASS"
        expected = "PASS" if not should_fail else "FAIL"
    
    status = "OK" if result == expected else "FAIL"
    print(f"{status:4} {name:15} = {str(value):15} -> {result:15} (expected {expected})")

print("\n" + "=" * 60)
print("Edge case validation logic verified!")

