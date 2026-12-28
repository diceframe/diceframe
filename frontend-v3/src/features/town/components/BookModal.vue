<script setup lang="ts">
import { computed, ref, watch } from 'vue'
import { useRouter } from 'vue-router'
import { useTownStore } from '../store'
import type { BookTab, SandboxBrush } from '../types'
import CharacterPortrait from './CharacterPortrait.vue'
import TownIcon from './TownIcon.vue'

const store = useTownStore()
const router = useRouter()

const tabs: BookTab[] = ['bag', 'residents', 'market', 'system']
const brushes: SandboxBrush[] = ['grass', 'dirt_path', 'stone_path', 'water', 'tree', 'lamp', 'clear']
const edibleIds = new Set(['berry', 'bread', 'ale', 'grilled_fish', 'carp_feast'])
const godEventKinds: Array<'festival_now' | 'caravan_now' | 'gold_rush' | 'blessing_rain'> = [
  'festival_now',
  'caravan_now',
  'gold_rush',
  'blessing_rain',
]

const bidPrice = ref(120)
const bridgeNameDraft = ref('')
const shelfItemId = ref('ale')
const shelfQty = ref(1)
const shelfPrice = ref(125)
const festivalItemId = ref('ale')

const ownedSellableItems = computed(() =>
  (store.activeTown?.inventory ?? []).filter(i => i.quantity > 0 && i.category !== 'seed'),
)

function syncShelfDefaultPrice(itemId: string) {
  const m = store.activeTown?.market.find(row => row.itemId === itemId)
  if (m) shelfPrice.value = Math.round(m.price * 1.15)
}

watch(
  () => store.activeTown,
  (t) => {
    if (!t) return
    if (t.caravan) bidPrice.value = Math.round(t.caravan.baseBidCap * 0.82)
    if (t.project && !bridgeNameDraft.value) bridgeNameDraft.value = t.project.customName
    const firstOwned = t.inventory.find(i => i.quantity > 0 && i.category !== 'seed')
    if (firstOwned && !t.inventory.some(i => i.id === shelfItemId.value && i.quantity > 0)) {
      shelfItemId.value = firstOwned.id
      syncShelfDefaultPrice(firstOwned.id)
    }
    if (firstOwned && !t.inventory.some(i => i.id === festivalItemId.value && i.quantity > 0)) {
      festivalItemId.value = firstOwned.id
    }
  },
  { immediate: true },
)

function submitShelfItem() {
  if (!shelfItemId.value) return
  store.listOnShelf(shelfItemId.value, shelfQty.value, shelfPrice.value)
}

function recipeInputsText(inputs: Record<string, number>): string {
  return Object.entries(inputs)
    .map(([id, qty]) => `${store.itemLabel(id)} ×${qty}`)
    .join(' + ')
}

function saveNow() {
  store.persist()
  store.notify(store.copy.systemSavedToast)
}

function isLorebookBound(id: string): boolean {
  return Boolean(store.activeTown?.lorebookWorldIds?.includes(id))
}

function isCardAlreadyInTown(cardId: string): boolean {
  return Boolean(store.activeTown?.npcs.some(n => n.sourceCardId === cardId))
}
</script>

<template>
  <div v-if="store.bookOpen && store.activeTown" class="book-backdrop" @click.self="store.closeOverlays()">
    <div class="town-parchment book-shell">
      <div class="book-tabs">
        <button data-df-ui="town"
          v-for="tab in tabs"
          :key="tab"
          class="book-tab"
          :class="{ active: store.activeBookTab === tab }"
          @click="store.openBook(tab)"
        >
          {{ store.copy.tabs[tab] }}
        </button>
        <button data-df-ui="town" class="book-close" @click="store.closeOverlays()">
          <TownIcon name="close" :size="14" />
        </button>
      </div>

      <!-- TAB 1: BAG & CRAFT -->
      <div v-if="store.activeBookTab === 'bag'" class="book-content">
        <div class="book-two-col">
          <div>
            <h4>{{ store.copy.bagTitle }}</h4>
            <div class="bag-grid">
              <div
                v-for="item in store.activeTown.inventory.filter(i => i.quantity > 0)"
                :key="item.id"
                class="bag-cell"
              >
                <span class="bag-icon"><TownIcon :name="store.itemIconName(item.id)" :size="20" /></span>
                <div class="bag-meta">
                  <strong>{{ store.itemLabel(item.id) }}</strong>
                  <small>×{{ item.quantity }}</small>
                </div>
                <button data-df-ui="town"
                  v-if="edibleIds.has(item.id)"
                  class="town-btn town-btn-sm town-btn-green"
                  @click="store.eatBerry(item.id)"
                >
                  {{ store.copy.bagEatAction }}
                </button>
              </div>
            </div>
          </div>

          <div class="craft-box">
            <h4>{{ store.copy.bagCraftTitle }}</h4>
            <div v-if="(store.activeTown.themeLabels?.recipes || []).length > 0" class="recipe-stack">
              <div
                v-for="r in store.activeTown.themeLabels?.recipes"
                :key="r.id"
                class="recipe-card"
              >
                <div>
                  <strong class="icon-heading"><TownIcon :name="store.itemIconName(r.output_id)" :size="15" /> {{ r.label }} → {{ store.itemLabel(r.output_id) }} ×{{ r.output_qty }}</strong>
                  <p>{{ recipeInputsText(r.inputs) }}</p>
                </div>
                <button data-df-ui="town" class="town-btn town-btn-sm" @click="store.craftRecipe(r.id)">
                  {{ store.copy.bagCraftAction }}
                </button>
              </div>
            </div>
            <div v-else class="recipe-card">
              <div>
                <strong class="icon-heading"><TownIcon name="ale" :size="15" /> {{ store.itemLabel('ale') }}</strong>
                <p>{{ store.copy.bagCraftAleDesc }}</p>
              </div>
              <button data-df-ui="town" class="town-btn town-btn-sm" @click="store.craftAle()">
                {{ store.copy.bagCraftAction }}
              </button>
            </div>

            <div class="recipe-card" style="margin-top: 10px">
              <div>
                <strong class="icon-heading"><TownIcon name="craft" :size="15" /> {{ store.copy.toolUpgradeTitle }} (Lv.{{ store.activeTown.toolLevel || 1 }})</strong>
                <p v-if="(store.activeTown.toolLevel || 1) >= 3">{{ store.copy.toolUpgradeMax }}</p>
              </div>
              <button data-df-ui="town"
                v-if="(store.activeTown.toolLevel || 1) < 3"
                class="town-btn town-btn-sm town-btn-green"
                @click="store.upgradeTools()"
              >
                {{
                  store.copy.toolUpgradeBtn(
                    (store.activeTown.toolLevel || 1) + 1,
                    120 * (store.activeTown.toolLevel || 1),
                    3 * (store.activeTown.toolLevel || 1),
                  )
                }}
              </button>
            </div>
          </div>
        </div>
      </div>

      <!-- TAB 2: RESIDENTS, CONTRACTS & DF CARD INVITE -->
      <div v-else-if="store.activeBookTab === 'residents'" class="book-content">
        <h4>{{ store.copy.residentsTitle }}</h4>
        <div class="resident-grid">
          <div v-for="npc in store.activeTown.npcs" :key="npc.id" class="resident-card">
            <CharacterPortrait :npc="npc" :image-url="npc.avatarUrl" :size="74" />
            <div class="resident-info">
              <div class="resident-head">
                <strong>{{ npc.name }}</strong>
                <span class="resident-role">{{ store.npcRoleLabel(npc) }}</span>
                <span class="resident-badge">
                  {{ npc.aiTier === 'deep' ? store.copy.residentsTierDeep : store.copy.residentsTierRoutine }}
                </span>
              </div>
              <p class="resident-desc">{{ store.npcPersonalityText(npc) }}</p>
              <div class="resident-stats">
                <span class="icon-heading"><TownIcon name="heart" :size="12" /> {{ store.copy.residentsTrust }} {{ npc.trust }}</span>
                <span>{{ store.copy.bondLabels[npc.bond || 'acquaintance'] }}</span>
                <span>{{ store.copy.residentsGold }} {{ npc.gold }}G</span>
                <button data-df-ui="town" class="town-btn town-btn-sm" @click="store.openDialogue(npc.id)">
                  {{ store.copy.residentsTalk }}
                </button>
                <button data-df-ui="town" class="town-btn town-btn-sm town-btn-wood" @click="store.exportNpcCard(npc.id)">
                  <TownIcon name="card" :size="12" /> {{ store.copy.exportNpcBtn }}
                </button>
              </div>
              <div class="resident-mem">
                <strong>{{ store.copy.residentsMemories }}：</strong>
                <span>{{ npc.memories[0] ?? store.copy.residentsNoMemory }}</span>
              </div>
            </div>
          </div>
        </div>

        <h4 style="margin-top: 16px">{{ store.copy.residentsContractsTitle }}</h4>
        <div v-if="store.activeTown.contracts.length === 0" class="muted-note">
          {{ store.copy.residentsNoContracts }}
        </div>
        <div v-else class="contract-list">
          <div v-for="ct in store.activeTown.contracts" :key="ct.id" class="contract-row">
            <strong class="icon-heading"><TownIcon name="scroll" :size="14" /> {{ ct.title }}</strong>
            <span>+{{ ct.dailyPayoutGold }}G / d</span>
            <small>{{ ct.daysRemaining }} d · {{ ct.status }}</small>
          </div>
        </div>

        <!-- DF Character Card Bridge -->
        <div class="df-bridge-box">
          <h4 class="icon-heading"><TownIcon name="card" :size="16" /> {{ store.copy.dfImportCharacterTitle }}</h4>
          <p v-if="store.dfCharacters.length === 0" class="muted-note">
            {{ store.copy.dfImportCharacterEmpty }}
          </p>
          <div v-else class="df-card-list">
            <div v-for="card in store.dfCharacters.slice(0, 12)" :key="card.id" class="df-card-row">
              <div class="df-card-meta">
                <strong>{{ card.name }}</strong>
                <small>{{ card.summary || card.id }}</small>
              </div>
              <button data-df-ui="town"
                class="town-btn town-btn-sm"
                :class="isCardAlreadyInTown(card.id) ? 'town-btn-wood' : 'town-btn-green'"
                :disabled="isCardAlreadyInTown(card.id)"
                @click="store.inviteDfCharacter(card.id)"
              >
                {{ isCardAlreadyInTown(card.id) ? 'OK' : store.copy.dfImportCharacterBtn }}
              </button>
            </div>
          </div>
        </div>
      </div>

      <!-- TAB 3: MARKET, CARAVAN AUCTION, BRIDGE PROJECT & GAZETTE -->
      <div v-else-if="store.activeBookTab === 'market'" class="book-content">
        <div v-if="store.activeTown.caravan?.active" class="caravan-auction-box">
          <div class="caravan-auction-head">
            <strong class="icon-heading"><TownIcon name="market" :size="15" /> {{ store.activeTown.caravan.name }} · {{ store.copy.caravanBidTitle }}</strong>
            <small>
              {{ store.itemLabel(store.activeTown.caravan.targetItemId) }} ×{{ store.activeTown.caravan.targetQty }}
              (Max {{ store.activeTown.caravan.baseBidCap }}G)
            </small>
          </div>
          <div class="caravan-bid-row">
            <label>{{ store.copy.caravanBidLabel }}</label>
            <input
              v-model.number="bidPrice"
              type="number"
              class="town-input bid-input"
              :min="30"
              :max="store.activeTown.caravan.baseBidCap"
            />
            <button data-df-ui="town" class="town-btn town-btn-sm town-btn-green" @click="store.submitCaravanBid(bidPrice)">
              {{ store.copy.caravanBidSubmit }}
            </button>
          </div>
        </div>

        <div v-if="store.activeTown.festival?.active" class="caravan-auction-box festival-box">
          <div class="caravan-auction-head">
            <strong class="icon-heading"><TownIcon name="trophy" :size="15" /> {{ store.activeTown.festival.name }} · {{ store.copy.festivalTitle }}</strong>
            <small>{{ store.copy.festivalTrophies(store.activeTown.festival.trophies || 0) }}</small>
          </div>
          <small>{{ store.copy.festivalSubmitLabel }}</small>
          <div class="caravan-bid-row">
            <select v-model="festivalItemId" class="town-select">
              <option v-for="it in ownedSellableItems" :key="it.id" :value="it.id">
                {{ store.itemLabel(it.id) }} (×{{ it.quantity }})
              </option>
            </select>
            <button data-df-ui="town" class="town-btn town-btn-sm town-btn-green" @click="store.submitFestival(festivalItemId)">
              <TownIcon name="trophy" :size="14" /> {{ store.copy.festivalSubmitBtn }}
            </button>
          </div>
        </div>

        <div class="book-two-col">
          <div>
            <h4>{{ store.copy.marketTitle }}</h4>
            <div class="market-list">
              <div v-for="row in store.activeTown.market" :key="row.itemId" class="market-row">
                <div class="market-name">
                  <strong class="icon-heading"><TownIcon :name="store.itemIconName(row.itemId)" :size="14" /> {{ store.itemLabel(row.itemId) }}</strong>
                  <small>
                    {{ store.copy.marketPrice }} {{ row.price }}G
                    <em v-if="row.trend === 'up'" class="trend-up">▲</em>
                    <em v-else-if="row.trend === 'down'" class="trend-down">▼</em>
                    · {{ store.copy.marketStock }} {{ row.stock }}
                  </small>
                </div>
                <div class="market-actions">
                  <button data-df-ui="town" class="town-btn town-btn-sm town-btn-wood" @click="store.tradeItem(row.itemId, 'buy')">
                    {{ store.copy.marketBuyOne }}
                  </button>
                  <button data-df-ui="town" class="town-btn town-btn-sm town-btn-green" @click="store.tradeItem(row.itemId, 'sell')">
                    {{ store.copy.marketSellOne }} ({{ store.getItemQty(row.itemId) }})
                  </button>
                </div>
              </div>
            </div>
          </div>

          <div class="right-col-stack">
            <!-- Self-Operated Shop Shelf -->
            <div class="project-card">
              <div class="shelf-head">
                <h4 class="icon-heading"><TownIcon name="stall" :size="16" /> {{ store.copy.shopTitle }}</h4>
                <span v-if="store.activeTown.festival" class="trophy-pill">
                  <TownIcon name="trophy" :size="11" /> {{ store.copy.festivalTrophies(store.activeTown.festival.trophies || 0) }}
                </span>
              </div>
              <small class="project-stat">
                {{ store.copy.shopStatsBadge(store.activeTown.decorScore ?? 50, store.activeTown.reputation ?? 50) }}
              </small>
              <div class="shelf-form">
                <select
                  v-model="shelfItemId"
                  class="town-select"
                  @change="syncShelfDefaultPrice(shelfItemId)"
                >
                  <option v-for="it in ownedSellableItems" :key="it.id" :value="it.id">
                    {{ store.itemLabel(it.id) }} (×{{ it.quantity }})
                  </option>
                </select>
                <input v-model.number="shelfQty" type="number" min="1" max="10" class="town-input shelf-num" />
                <input v-model.number="shelfPrice" type="number" min="5" max="600" class="town-input shelf-num" />
                <button data-df-ui="town" class="town-btn town-btn-sm" @click="submitShelfItem()">
                  {{ store.copy.shopListBtn }}
                </button>
              </div>
              <div v-if="(store.activeTown.shopShelf || []).length === 0" class="muted-note" style="margin-top: 8px">
                {{ store.copy.shopEmpty }}
              </div>
              <div v-else class="df-card-list" style="margin-top: 8px">
                <div v-for="slot in store.activeTown.shopShelf" :key="slot.id" class="df-card-row">
                  <div class="df-card-meta">
                    <strong>{{ store.itemLabel(slot.itemId) }} ×{{ slot.qty }}</strong>
                    <small>{{ slot.price }}G / ea</small>
                  </div>
                  <button data-df-ui="town" class="town-btn town-btn-sm town-btn-wood" @click="store.removeFromShelf(slot.id)">
                    {{ store.copy.shopRemoveBtn }}
                  </button>
                </div>
                <button data-df-ui="town" class="town-btn town-btn-sm town-btn-green" @click="store.runShopTick()">
                  <TownIcon name="coin" :size="14" /> {{ store.copy.shopOpenStallBtn }}
                </button>
              </div>
            </div>

            <div v-if="store.activeTown.project" class="project-card">
              <h4 class="icon-heading"><TownIcon name="hammer" :size="16" /> {{ store.activeTown.project.title || store.copy.projectHeader }}</h4>
              <p v-if="store.activeTown.project.completed" class="project-done">
                {{ store.copy.projectCompletedBadge(store.activeTown.project.customName) }}
              </p>
              <template v-else>
                <small class="project-stat">
                  {{
                    store.copy.projectProgress(
                      store.activeTown.project.contributedWood,
                      store.activeTown.project.requiredWood,
                      store.activeTown.project.contributedGold,
                      store.activeTown.project.requiredGold,
                    )
                  }}
                </small>
                <div class="project-form">
                  <input
                    v-model="bridgeNameDraft"
                    class="town-input"
                    :placeholder="store.copy.projectNamePlaceholder"
                  />
                  <button data-df-ui="town" class="town-btn town-btn-sm town-btn-green" @click="store.contributeProject(bridgeNameDraft)">
                    <TownIcon name="hammer" :size="13" /> {{ store.copy.projectContributeBtn }}
                  </button>
                </div>
              </template>
            </div>

            <div class="project-card">
              <h4 class="icon-heading"><TownIcon name="mail" :size="16" /> {{ store.copy.mailboxTitle }}</h4>
              <p v-if="!(store.activeTown.mailbox || []).length" class="muted-note">
                {{ store.copy.mailboxEmpty }}
              </p>
              <div v-else class="df-card-list">
                <div v-for="mail in store.activeTown.mailbox" :key="mail.id" class="df-card-row">
                  <div class="df-card-meta">
                    <strong>{{ mail.fromName }} (Day {{ mail.day }})</strong>
                    <small>{{ store.copy.mailNotes[mail.noteCode] || mail.noteCode }}</small>
                  </div>
                  <button data-df-ui="town"
                    class="town-btn town-btn-sm"
                    :class="mail.claimed ? 'town-btn-wood' : 'town-btn-green'"
                    :disabled="mail.claimed"
                    @click="store.claimMail(mail.id)"
                  >
                    {{ mail.claimed ? 'OK' : store.copy.mailboxClaimBtn }}
                  </button>
                </div>
              </div>
            </div>

            <div>
              <h4 class="icon-heading"><TownIcon name="scroll" :size="16" /> {{ store.copy.marketGazetteHeader }}</h4>
              <div class="gazette-list">
                <div v-for="g in store.activeTown.gazette" :key="g.id" class="gazette-item">
                  <span class="gazette-day">Day {{ g.day }}</span>
                  <p>{{ g.text }}</p>
                </div>
              </div>
            </div>
          </div>
        </div>
      </div>

      <!-- TAB 4: SYSTEM, SANDBOX & DF LOREBOOK BINDING -->
      <div v-else class="book-content">
        <h4>{{ store.copy.systemTitle }}</h4>
        <div class="system-grid">
          <div class="system-row">
            <div>
              <strong class="icon-heading"><TownIcon name="hammer" :size="15" /> {{ store.copy.systemSandboxToggle }}</strong>
              <p>{{ store.copy.systemSandboxDesc }}</p>
            </div>
            <button data-df-ui="town"
              class="town-btn town-btn-sm"
              :class="store.activeTown.sandboxEnabled ? 'town-btn-green' : 'town-btn-wood'"
              @click="store.toggleSandbox()"
            >
              {{ store.activeTown.sandboxEnabled ? 'ON' : 'OFF' }}
            </button>
          </div>

          <div v-if="store.activeTown.sandboxEnabled" class="brush-picker">
            <span>{{ store.copy.systemBrushLabel }}：</span>
            <button data-df-ui="town"
              v-for="b in brushes"
              :key="b"
              class="town-btn town-btn-sm"
              :class="store.activeBrush === b ? 'town-btn-green' : 'town-btn-wood'"
              @click="store.activeBrush = b"
            >
              {{ store.copy.brushes[b] }}
            </button>
          </div>

          <div class="system-row">
            <div>
              <strong class="icon-heading"><TownIcon name="share" :size="15" /> {{ store.copy.shareTitle }}</strong>
              <p>{{ store.copy.shareDesc }}</p>
            </div>
            <div class="market-actions">
              <button data-df-ui="town"
                v-if="!store.activeTown.shareCode"
                class="town-btn town-btn-sm town-btn-green"
                @click="store.updateShareStatus(false)"
              >
                {{ store.copy.shareEnableBtn }}
              </button>
              <template v-else>
                <button data-df-ui="town" class="town-btn town-btn-sm town-btn-green" @click="store.copyShareLink()">
                  <TownIcon name="share" :size="13" /> {{ store.copy.shareCopyBtn }}
                </button>
                <button data-df-ui="town" class="town-btn town-btn-sm town-btn-danger" @click="store.updateShareStatus(true)">
                  {{ store.copy.shareDisableBtn }}
                </button>
              </template>
            </div>
          </div>

          <div class="system-row">
            <strong class="icon-heading"><TownIcon name="speaker" :size="15" /> {{ store.copy.systemSoundToggle }}</strong>
            <button data-df-ui="town"
              class="town-btn town-btn-sm"
              :class="store.soundEnabled ? 'town-btn-green' : 'town-btn-wood'"
              @click="store.setSoundEnabled(!store.soundEnabled)"
            >
              {{ store.soundEnabled ? 'ON' : 'OFF' }}
            </button>
          </div>

          <!-- Host World Event Broadcast -->
          <div class="df-bridge-box">
            <h4 class="icon-heading"><TownIcon name="bolt" :size="16" /> {{ store.copy.godEventTitle }}</h4>
            <p class="muted-note" style="margin-bottom: 8px">{{ store.copy.godEventDesc }}</p>
            <div class="lorebook-chips">
              <button
                v-for="ev in godEventKinds"
                :key="ev"
                data-df-ui="town"
                class="town-btn town-btn-sm"
                @click="store.triggerGodEvent(ev)"
              >
                {{ store.copy.godEvents[ev] }}
              </button>
            </div>
          </div>

          <!-- DF Lorebook Binding -->
          <div class="df-bridge-box">
            <h4 class="icon-heading"><TownIcon name="book" :size="16" /> {{ store.copy.dfLorebooksTitle }}</h4>
            <p v-if="store.dfLorebooks.length === 0" class="muted-note">
              {{ store.copy.dfLorebooksEmpty }}
            </p>
            <div v-else class="lorebook-chips">
              <button data-df-ui="town"
                v-for="lb in store.dfLorebooks"
                :key="lb.id"
                class="town-btn town-btn-sm"
                :class="isLorebookBound(lb.id) ? 'town-btn-green' : 'town-btn-wood'"
                @click="store.toggleLorebookBinding(lb.id)"
              >
                {{ isLorebookBound(lb.id) ? '[+] ' : '' }}{{ lb.name }} ({{ lb.entryCount }})
              </button>
            </div>
          </div>

          <div class="system-footer-actions">
            <button data-df-ui="town" class="town-btn town-btn-green" @click="saveNow()">
              <TownIcon name="save" :size="15" /> {{ store.copy.systemSaveNow }}
            </button>
            <button data-df-ui="town" class="town-btn town-btn-wood" @click="router.push({ name: 'town-lobby' })">
              <TownIcon name="home" :size="15" /> {{ store.copy.systemReturnLobby }}
            </button>
            <button data-df-ui="town" class="town-btn town-btn-wood" @click="router.push({ name: 'overview' })">
              <TownIcon name="back" :size="15" /> {{ store.copy.systemReturnDf }}
            </button>
          </div>
        </div>
      </div>
    </div>
  </div>
</template>

<style scoped>
.book-backdrop {
  position: fixed;
  inset: 0;
  z-index: 340;
  display: grid;
  place-items: center;
  background: rgba(16, 10, 5, 0.56);
  backdrop-filter: blur(3px);
}

.book-shell {
  width: min(880px, 94vw);
  max-height: 84vh;
  display: flex;
  flex-direction: column;
  overflow: hidden;
}

.book-tabs {
  display: flex; overflow-x: auto; white-space: nowrap;
  align-items: center;
  gap: 6px;
  padding: 10px 14px 0;
  background: linear-gradient(180deg, #6b4324 0%, #523117 100%);
  border-bottom: 3px solid #3c210e;
}

.book-tab {
  padding: 8px 14px;
  border: 2px solid #3c210e;
  border-bottom: none;
  border-radius: 9px 9px 0 0;
  background: #7c4f2c;
  color: #f3dfba;
  font-weight: 700;
  font-size: 13px;
  cursor: pointer; flex-shrink: 0; white-space: nowrap;
}

.book-tab.active {
  background: #f9efd8;
  color: #3a210f;
  transform: translateY(2px);
}

.book-close {
  margin-left: auto;
  margin-bottom: 6px;
  width: 30px;
  height: 30px;
  border-radius: 8px;
  border: 2px solid #2e190b;
  background: #c8523d;
  color: #fff;
  font-weight: 800;
  cursor: pointer; flex-shrink: 0;
}

.book-content {
  padding: 18px 20px;
  overflow-y: auto;
}

.book-content h4 {
  margin: 0 0 10px;
  font-size: 16px;
  color: #4f2c14;
}

.book-two-col {
  display: grid;
  grid-template-columns: 1.2fr 1fr;
  gap: 18px;
}

.right-col-stack {
  display: flex;
  flex-direction: column;
  gap: 14px;
}

@media (max-width: 720px) {
  .book-two-col {
    grid-template-columns: 1fr;
  }
}

.bag-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(175px, 1fr));
  gap: 8px;
}

.bag-cell {
  display: flex;
  align-items: center;
  gap: 8px;
  padding: 8px 10px;
  border-radius: 9px;
  background: #fff9eb;
  border: 2px solid #c9a168;
}

.bag-icon {
  display: inline-flex;
  align-items: center;
  justify-content: center;
  width: 32px;
  height: 32px;
  border-radius: 8px;
  background: rgba(124, 79, 44, 0.14);
  color: #5b3315;
}

.icon-heading {
  display: inline-flex;
  align-items: center;
  gap: 6px;
}

.bag-meta {
  flex: 1;
  display: flex;
  flex-direction: column;
  line-height: 1.2;
}

.bag-meta strong {
  font-size: 13px;
}

.bag-meta small {
  font-size: 12px;
  color: #7c512d;
  font-weight: 700;
}

.recipe-card,
.project-card,
.df-bridge-box {
  padding: 12px 14px;
  border-radius: 10px;
  background: #fff9eb;
  border: 2px solid #c9a168;
}

.recipe-card {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
}

.recipe-card p {
  margin: 4px 0 0;
  font-size: 12px;
  color: #734c2b;
}

.recipe-stack {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.festival-box {
  background: linear-gradient(180deg, #ffe2ee 0%, #f7bdd6 100%);
  border-color: #9d2458;
}

.shelf-head {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
}

.trophy-pill {
  font-size: 11px;
  font-weight: 800;
  padding: 2px 8px;
  border-radius: 999px;
  background: #f5c24c;
  color: #3a1f0b;
}

.shelf-form {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}

.town-select {
  flex: 1;
  min-width: 130px;
  padding: 7px 10px;
  border-radius: 8px;
  border: 2px solid #7d5330;
  background: #fff9eb;
  color: #341d0f;
  font-size: 13px;
  font-weight: 600;
}

.shelf-num {
  width: 66px !important;
  padding: 7px 8px !important;
}

.caravan-auction-box {
  margin-bottom: 14px;
  padding: 12px 14px;
  border-radius: 10px;
  background: linear-gradient(180deg, #ffefc2 0%, #f5d88e 100%);
  border: 2px solid #99581f;
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.caravan-auction-head {
  display: flex;
  justify-content: space-between;
  align-items: center;
  flex-wrap: wrap;
  gap: 6px;
}

.caravan-bid-row {
  display: flex;
  align-items: center;
  gap: 10px;
  flex-wrap: wrap;
  font-size: 13px;
  font-weight: 700;
}

.bid-input {
  width: 110px;
}

.project-stat {
  display: block;
  margin-bottom: 8px;
  font-size: 12px;
  font-weight: 700;
  color: #7a4b20;
}

.project-form {
  display: flex;
  gap: 8px;
}

.project-done {
  margin: 0;
  font-weight: 800;
  color: #2f6d31;
}

.df-bridge-box {
  margin-top: 14px;
}

.df-card-list {
  display: flex;
  flex-direction: column;
  gap: 7px;
}

.df-card-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 10px;
  padding: 7px 9px;
  border-radius: 8px;
  background: rgba(124, 79, 44, 0.08);
}

.df-card-meta {
  display: flex;
  flex-direction: column;
  min-width: 0;
}

.df-card-meta small {
  font-size: 11px;
  color: #6d4726;
  white-space: nowrap;
  overflow: hidden;
  text-overflow: ellipsis;
}

.lorebook-chips {
  display: flex;
  flex-wrap: wrap;
  gap: 7px;
}

.resident-grid {
  display: grid;
  grid-template-columns: repeat(auto-fill, minmax(360px, 1fr));
  gap: 12px;
}

.resident-card {
  display: flex;
  gap: 12px;
  padding: 10px;
  border-radius: 10px;
  background: #fff9eb;
  border: 2px solid #cba36b;
}

.resident-info {
  flex: 1;
  min-width: 0;
  display: flex;
  flex-direction: column;
  gap: 5px;
}

.resident-head {
  display: flex;
  align-items: center;
  gap: 6px;
  flex-wrap: wrap;
}

.resident-role {
  font-size: 12px;
  color: #7c512d;
}

.resident-badge {
  margin-left: auto;
  font-size: 10px;
  padding: 2px 6px;
  border-radius: 999px;
  background: #5b3a22;
  color: #ffefc8;
}

.resident-desc {
  margin: 0;
  font-size: 12px;
  color: #55351e;
}

.resident-stats {
  display: flex;
  align-items: center;
  gap: 10px;
  font-size: 12px;
  font-weight: 700;
}

.resident-mem {
  font-size: 11px;
  color: #6d4829;
  background: rgba(124, 79, 44, 0.1);
  padding: 4px 7px;
  border-radius: 6px;
}

.contract-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.contract-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  padding: 8px 12px;
  border-radius: 8px;
  background: #fff9eb;
  border: 2px solid #b6894b;
  font-size: 13px;
}

.muted-note {
  font-size: 13px;
  color: #7c512d;
  margin: 0;
}

.market-list,
.gazette-list {
  display: flex;
  flex-direction: column;
  gap: 8px;
}

.market-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 8px;
  padding: 8px 10px;
  border-radius: 9px;
  background: #fff9eb;
  border: 2px solid #c9a168;
}

.market-name {
  display: flex;
  flex-direction: column;
}

.market-name small {
  font-size: 12px;
  color: #6f4928;
}

.trend-up {
  color: #2c7a3b;
  font-style: normal;
}

.trend-down {
  color: #b83a2d;
  font-style: normal;
}

.market-actions {
  display: flex;
  gap: 6px;
}

.gazette-item {
  padding: 8px 10px;
  border-radius: 8px;
  background: #fff9eb;
  border-left: 4px solid #c88d32;
}

.gazette-day {
  font-size: 11px;
  font-weight: 800;
  color: #8f5722;
}

.gazette-item p {
  margin: 3px 0 0;
  font-size: 13px;
  line-height: 1.45;
}

.system-grid {
  display: flex;
  flex-direction: column;
  gap: 12px;
}

.system-row {
  display: flex;
  align-items: center;
  justify-content: space-between;
  gap: 12px;
  padding: 12px 14px;
  border-radius: 10px;
  background: #fff9eb;
  border: 2px solid #c9a168;
}

.system-row p {
  margin: 4px 0 0;
  font-size: 12px;
  color: #734c2b;
}

.brush-picker {
  display: flex;
  flex-wrap: wrap;
  align-items: center;
  gap: 6px;
  padding: 10px 12px;
  border-radius: 9px;
  background: rgba(110, 69, 38, 0.12);
}

.system-footer-actions {
  display: flex;
  flex-wrap: wrap;
  gap: 10px;
  padding-top: 6px;
}
</style>
