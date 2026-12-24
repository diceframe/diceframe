import { ref } from 'vue'

// Shared counter bumped when the server reports a travel/map-relevant ruleset
// state change (e.g. a pending travel request), so map and travel panels
// refetch authoritative data even when the current location did not change.
export const travelRefreshSeq = ref(0)

export function requestTravelRefresh(): void {
  travelRefreshSeq.value += 1
}
