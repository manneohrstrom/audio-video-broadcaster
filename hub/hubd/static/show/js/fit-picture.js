// A camera's picture in a shape that isn't its own.

/** A size, standing upright. */
export function upright({ width, height }) { return { width: height, height: width }; }

/** Where a picture goes: whole, with black around it, or filling everything, with what sticks out cut off.
 *  @param {{ width: number, height: number }} its @param {{ width: number, height: number }} ours @param {boolean} filling
 *  @returns {[number, number, number, number]} x, y, width, height */
export function placeOf(its, ours, filling) {
  const across = ours.width / its.width, down = ours.height / its.height, scale = filling ? Math.max(across, down) : Math.min(across, down);
  const width = its.width * scale, height = its.height * scale;
  return [(ours.width - width) / 2, (ours.height - height) / 2, width, height];
}
