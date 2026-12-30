/**
 * What the pointer ray hit inside AR: a zone of the building, or one of the two
 * controls that hang with the legend (the rule / status switch, and the exit).
 * Kept apart from ARScene.jsx so it can be tested without a headset.
 */

/**
 * `hits`: the result of Raycaster.intersectObjects, nearest first.
 * Returns { zone }, { viewSwitch: true } or { exit: true }; { zone: null } when
 * nothing that can be pressed was hit.
 */
export function pickedFrom(hits) {
  for (const hit of hits) {
    for (let obj = hit.object; obj; obj = obj.parent) {
      if (obj.userData?.exitAr) return { exit: true };
      if (obj.userData?.viewSwitch) return { viewSwitch: true };
      if (obj.userData?.zone) return { zone: obj.userData.zone };
    }
  }
  return { zone: null };
}
