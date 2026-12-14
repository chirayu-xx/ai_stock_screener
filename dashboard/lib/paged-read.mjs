/**
 * Every row of a read whose length is not known up front, `atOnce` pages at a time: a batch of pages
 * goes out together, and the first short page ends it. One page after another, the Blend's ~2,500
 * call outlooks were three round trips in a row (1.7 s, 14 Dec 2026).
 * @template T
 * @param {(from: number, to: number) => PromiseLike<{ data: T[] | null; error: { message: string } | null }>} readPage
 * @param {number} pageSize
 * @param {number} atOnce
 * @returns {Promise<T[]>} the rows in page order; throws on the first failed page
 */
export async function readPages(readPage, pageSize, atOnce) {
  const rows = [];
  for (let from = 0; ; from += pageSize * atOnce) {
    const batch = Array.from({ length: atOnce }, (_, at) => from + at * pageSize);
    const pages = await Promise.all(batch.map((start) => readPage(start, start + pageSize - 1)));
    for (const { data, error } of pages) {
      if (error) throw new Error(error.message);
      const page = data ?? [];
      rows.push(...page);
      if (page.length < pageSize) return rows;
    }
  }
}
