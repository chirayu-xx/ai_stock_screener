/**
 * Reads a page draws from before all of them are in (lib/stock-reads.ts).
 */

/**
 * Every promise in `reads` as one object, handed over on the way: once each name in `first` is
 * in, `onPart` gets the values so far, then again as each later one lands. A name missing from a
 * part is still being read; null is an answer. Rejects when any read does.
 */
export async function readInParts(reads, first, onPart) {
  const parts = {};
  let drawn = false;
  const landed = Object.fromEntries(
    Object.entries(reads).map(([name, read]) => [
      name,
      read.then((value) => {
        parts[name] = value;
        if (drawn) onPart({ ...parts });
      }),
    ]),
  );
  Promise.all(first.map((name) => landed[name])).then(
    () => {
      drawn = true;
      onPart({ ...parts });
    },
    () => undefined, // the whole read reports it
  );
  await Promise.all(Object.values(landed));
  return parts;
}

/**
 * `read(actual)`, begun early for `expected` (a promise of the likely value, or of nothing). The
 * early read is used only when the guess was right; otherwise its result is dropped and the read
 * is made again. null when there is no `actual`.
 */
export async function readAhead(expected, actual, read) {
  const early = expected.then((guess) => {
    if (guess === null || guess === undefined) return null;
    const result = read(guess);
    result.catch(() => undefined); // a wrong guess's failure is nobody's
    return { guess, result };
  });
  const [ahead, value] = await Promise.all([early, actual]);
  if (value === null || value === undefined) return null;
  return ahead?.guess === value ? ahead.result : read(value);
}
