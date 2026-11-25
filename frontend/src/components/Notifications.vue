<script setup>
import { Undo2, X } from '@lucide/vue'
import { computed, ref, watch } from 'vue'
import { ToastAction, ToastClose, ToastDescription, ToastProvider, ToastRoot, ToastViewport } from 'reka-ui'
import { dismiss, notifications } from '../utils/notify.js'
import UiButton from './ui/UiButton.vue'
import UiIconButton from './ui/UiIconButton.vue'

const sticky = computed(() => notifications.value.filter((n) => n.sticky))
const transient = computed(() => notifications.value.filter((n) => !n.sticky))

// WHY: reka-ui's ToastProvider keeps isClosePausedRef true when a toast is closed via pointer click on ToastClose/ToastAction; remounting after the batch empties resets it so later toasts still auto-dismiss.
const providerKey = ref(0)
watch(() => transient.value.length, (len, prev) => {
  if (prev > 0 && len === 0) providerKey.value++
})

function classes(n) {
  if (n.severity === 'warning') return 'border-warning/40 bg-warning/10 text-warning'
  if (n.severity === 'success') return 'border-success/40 bg-success/10 text-success'
  return 'border-danger/40 bg-danger/10 text-danger'
}

function toastClasses(n) {
  if (n.severity === 'warning') return 'border-warning bg-warning text-white dark:text-app'
  if (n.severity === 'success') return 'border-success bg-success text-white dark:text-app'
  return 'border-danger bg-danger text-on-danger'
}
</script>

<template>
  <div v-if="sticky.length" class="border-b border-edge">
    <div v-for="n in sticky" :key="n.id" class="flex items-start gap-2 border-b px-3 py-2 text-xs last:border-b-0" :class="classes(n)">
      <div class="min-w-0 flex-1 space-y-1">
        <p>{{ n.text }}<span v-if="n.count > 1"> ({{ n.count }})</span></p>
        <pre v-if="n.detail" class="overflow-x-auto rounded bg-surface p-2">{{ n.detail }}</pre>
      </div>
      <UiButton v-if="n.action" class="shrink-0" size="compact" @click="n.action.fn">{{ n.action.label }}</UiButton>
      <UiIconButton class="shrink-0" :label="$t('common.dismiss')" @click="dismiss(n.id)"><X :size="14" /></UiIconButton>
    </div>
  </div>

  <ToastProvider :key="providerKey" :duration="4000">
    <ToastRoot
      v-for="n in transient"
      :key="n.id"
      :open="true"
      :type="n.foreground ? 'foreground' : 'background'"
      :class="['flex items-center gap-2 rounded-md border px-3 py-1.5 text-xs shadow-lg', toastClasses(n)]"
      @update:open="(open) => !open && dismiss(n.id)"
    >
      <ToastDescription class="min-w-0 flex-1 leading-snug">{{ n.text }}<span v-if="n.count > 1"> ({{ n.count }})</span></ToastDescription>
      <ToastAction
        v-if="n.action"
        :alt-text="n.action.label"
        :title="n.action.label"
        :aria-label="n.action.label"
        class="inline-flex size-5 shrink-0 items-center justify-center rounded opacity-85 outline-none hover:bg-black/15 hover:opacity-100 focus-visible:ring-2 focus-visible:ring-focus"
        @click="n.action.fn"
      >
        <Undo2 :size="14" />
        <span class="sr-only">{{ n.action.label }}</span>
      </ToastAction>
      <ToastClose
        :title="$t('common.dismiss')"
        :aria-label="$t('common.dismiss')"
        class="inline-flex size-5 shrink-0 items-center justify-center rounded opacity-85 outline-none hover:bg-black/15 hover:opacity-100 focus-visible:ring-2 focus-visible:ring-focus"
      >
        <X :size="14" />
        <span class="sr-only">{{ $t('common.dismiss') }}</span>
      </ToastClose>
    </ToastRoot>
    <ToastViewport class="fixed bottom-3 left-1/2 z-50 flex w-auto max-w-[min(22rem,calc(100vw-1.5rem))] -translate-x-1/2 flex-col-reverse items-center gap-2 outline-none" />
  </ToastProvider>
</template>
