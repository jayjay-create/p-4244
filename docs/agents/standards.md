<!-- devloop: 0.242.0 508737215 -->
# Coding rules

The rules of this project beyond what a tool enforces.

- A test of a date rule uses an input for which the rule changes the result.
- A change or preview of a stored entry starts from its stored state and applies only
  the fields the user changed; what was ticked stays ticked.
- A data file or copy that cannot be read or seen is never treated as empty, and data
  nobody entered never replaces a copy.
- Every response of the server forbids other pages to frame it.
- The page never sends an input it cannot read as empty; it reports it.
- An action on the page that removes or ends something, or drops typed input, asks first.
