export function pdfBoxInPoints(box: number[] | null | undefined, page: number[]): number[] | null {
  if (box?.length !== 4 || page.length !== 4 || ![...box, ...page].every(Number.isFinite)) return null;
  const [left, top, right, bottom] = box;
  const [x0, y0, x1, y1] = page;
  if (left < 0 || top < 0 || right <= left || bottom <= top || right > x1 - x0 || bottom > y1 - y0) return null;
  // Stored boxes are top-left, unrotated points. PDF.js applies the page rotation through its viewport.
  return [x0 + left, y1 - bottom, x0 + right, y1 - top];
}
