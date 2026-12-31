/** The same list with the one at `from` moved to the place `to`. */
export function moved(list, from, to) {
  const others = list.filter((_, place) => place !== from);
  return [...others.slice(0, to), list[from], ...others.slice(to)];
}
