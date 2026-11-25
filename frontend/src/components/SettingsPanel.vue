<script setup>
import { computed } from 'vue'
import { TabsContent, TabsList, TabsRoot, TabsTrigger } from 'reka-ui'
import { tr } from '../i18n/index.js'
import { clampEffort, effectiveSettings, RESEARCH_MODEL_FIELDS } from '../state/settings.js'
import {
  createFromTemplate,
  deleteConversation,
  downloadExport,
  globalSettings,
  modelEffortLevels,
  modelSupportsCache,
  modelSupportsTools,
  saveAsTemplate,
  workspaces,
} from '../state/store.js'
import { confirmDelete } from '../utils/confirm.js'
import { notify } from '../utils/notify.js'
import { showThinkingAndSearch } from '../utils/prefs.js'
import ModelSelect from './ModelSelect.vue'
import OverrideReset from './settings/OverrideReset.vue'
import TransferControls from './TransferControls.vue'
import UiButton from './ui/UiButton.vue'
import UiDisclosure from './ui/UiDisclosure.vue'
import UiNumberField from './ui/UiNumberField.vue'
import UiSelect from './ui/UiSelect.vue'
import UiSlider from './ui/UiSlider.vue'
import UiSwitch from './ui/UiSwitch.vue'

const props = defineProps({ convo: Object })
const emit = defineEmits(['close'])

const eff = (k) => props.convo.settings[k] ?? globalSettings.value[k]
const cacheSupported = computed(() => modelSupportsCache(eff('model')))
const effortOptions = computed(() => modelEffortLevels(eff('model')))
const toolsSupported = computed(() => modelSupportsTools(eff('model')))
const showTrace = computed(() => props.convo.showThinkingAndSearch ?? showThinkingAndSearch.value)
const overridden = (k) => props.convo.settings[k] !== undefined
const setOv = (k, v) => {
  if (v === null || v === '') delete props.convo.settings[k]
  else props.convo.settings[k] = v
}
const reset = (k) => delete props.convo.settings[k]
const setShowTrace = (value) => { props.convo.showThinkingAndSearch = value }
const resetShowTrace = () => delete props.convo.showThinkingAndSearch

function saveTemplate() {
  saveAsTemplate(props.convo)
  notify({ key: 'template', severity: 'success', foreground: true, text: tr('settings.templateCreated') })
}

function newFromTemplate() {
  createFromTemplate(props.convo)
  emit('close')
}

async function remove() {
  const message = tr(props.convo.isTemplate ? 'confirm.deleteTemplate' : 'confirm.deleteConversation')
  if (await confirmDelete(message)) {
    deleteConversation(props.convo.id)
    emit('close')
  }
}
</script>

<template>
  <div class="space-y-4 text-sm">
    <div v-if="workspaces.length">
      <label class="mb-1 block text-muted">{{ $t('settings.workspaceHelp') }}</label>
      <UiSelect
        :model-value="convo.workspaceId || ''"
        :aria-label="$t('settings.workspaceHelp')"
        :options="[{ value: '', label: $t('common.none') }, ...workspaces.map(w => ({ value: w.id, label: w.name }))]"
        @update:model-value="convo.workspaceId = $event || null"
      />
    </div>

    <TabsRoot default-value="chat" class="space-y-3">
      <TabsList class="flex gap-0.5 overflow-x-auto border-b border-edge py-2">
        <TabsTrigger
          v-for="tab in ['chat', 'context', 'tools', 'research', 'data']"
          :key="tab"
          :value="tab"
          class="shrink-0 rounded-md px-3 py-1.5 text-sm text-muted outline-none transition-colors hover:bg-surface2 focus-visible:ring-2 focus-visible:ring-focus data-[state=active]:bg-accent/10 data-[state=active]:text-base"
        >
          {{ $t(`settings.tab${tab.charAt(0).toUpperCase() + tab.slice(1)}`) }}
        </TabsTrigger>
      </TabsList>

      <TabsContent value="chat" class="space-y-3 outline-none">
        <div>
          <div class="mb-1 flex items-center justify-between text-muted">
            <span>{{ $t('common.model') }}</span>
            <OverrideReset :overridden="overridden('model')" @use-global="reset('model')" />
          </div>
          <ModelSelect :model-value="eff('model')" :label="$t('common.model')" @update:model-value="setOv('model', $event)" />
        </div>

        <div>
          <div class="mb-1 flex items-center justify-between text-muted">
            <span>{{ $t('settings.utilityModel') }}</span>
            <OverrideReset :overridden="overridden('utility_model')" @use-global="reset('utility_model')" />
          </div>
          <ModelSelect :model-value="eff('utility_model')" :label="$t('settings.utilityModel')" @update:model-value="setOv('utility_model', $event)" />
        </div>

        <div>
          <div class="mb-1 flex items-center justify-between text-muted">
            <span>{{ $t('settings.thinkingEffort') }}</span>
            <OverrideReset :overridden="overridden('effort')" @use-global="reset('effort')" />
          </div>
          <UiSelect
            v-if="effortOptions.length > 1"
            :model-value="clampEffort(effortOptions, eff('effort') || '')"
            :aria-label="$t('settings.thinkingEffort')"
            :options="effortOptions.map(value => ({ value, label: $t(`effort.${value || 'off'}`) }))"
            @update:model-value="setOv('effort', $event)"
          />
        </div>

        <UiSwitch :model-value="showTrace" :label="$t('settings.showThinkingAndSearch')" @update:model-value="setShowTrace">
          <template #action>
            <OverrideReset :overridden="convo.showThinkingAndSearch !== undefined" @use-global="resetShowTrace" />
          </template>
        </UiSwitch>

        <UiDisclosure>
          <template #title><span class="text-muted">{{ $t('settings.advanced') }}</span></template>
          <div class="space-y-3">
            <div>
              <div class="mb-1 flex items-center justify-between text-muted">
                <span>{{ $t('settings.temperature', { value: eff('temperature') }) }}</span>
                <OverrideReset :overridden="overridden('temperature')" @use-global="reset('temperature')" />
              </div>
              <UiSlider :model-value="eff('temperature')" :label="$t('settings.temperature', { value: eff('temperature') })" :min="0" :max="1" :step="0.1" @update:model-value="setOv('temperature', $event)" />
            </div>
            <div>
              <div class="mb-1 flex items-center justify-between text-muted">
                <span>{{ $t('settings.maxTokens') }}</span>
                <OverrideReset :overridden="overridden('max_tokens')" @use-global="reset('max_tokens')" />
              </div>
              <UiNumberField :model-value="eff('max_tokens')" :label="$t('settings.maxTokens')" :min="1" @update:model-value="setOv('max_tokens', $event)" />
            </div>
          </div>
        </UiDisclosure>
      </TabsContent>

      <TabsContent value="context" class="space-y-3 outline-none">
        <div>
          <div class="mb-1 flex items-center justify-between text-muted">
            <span>{{ $t('settings.messagesToSend') }}</span>
            <OverrideReset :overridden="overridden('num_messages_to_send')" @use-global="reset('num_messages_to_send')" />
          </div>
          <UiNumberField :model-value="eff('num_messages_to_send')" :label="$t('settings.messagesToSend')" :min="1" @update:model-value="setOv('num_messages_to_send', $event)" />
        </div>

        <UiSwitch :model-value="eff('send_system_prompt')" :label="$t('settings.sendSystem')" @update:model-value="setOv('send_system_prompt', $event)">
          <template #action>
            <OverrideReset :overridden="overridden('send_system_prompt')" @use-global="reset('send_system_prompt')" />
          </template>
        </UiSwitch>

        <UiSwitch :model-value="eff('structure_system_prompt')" :label="$t('settings.structureSystemPrompt')" :help="$t('settings.structureSystemPromptHelp')" @update:model-value="setOv('structure_system_prompt', $event)">
          <template #action>
            <OverrideReset :overridden="overridden('structure_system_prompt')" @use-global="reset('structure_system_prompt')" />
          </template>
        </UiSwitch>

        <UiSwitch :model-value="eff('use_memory')" :label="$t('settings.compressHistory')" @update:model-value="setOv('use_memory', $event)">
          <template #action>
            <OverrideReset :overridden="overridden('use_memory')" @use-global="reset('use_memory')" />
          </template>
        </UiSwitch>

        <div v-if="eff('use_memory')">
          <div class="mb-1 flex items-center justify-between text-muted">
            <span>{{ $t('settings.messagesToSummarise') }}</span>
            <OverrideReset :overridden="overridden('summarize_n')" @use-global="reset('summarize_n')" />
          </div>
          <UiNumberField :model-value="eff('summarize_n')" :label="$t('settings.messagesToSummarise')" :min="1" @update:model-value="setOv('summarize_n', $event)" />
        </div>

        <UiSwitch :model-value="eff('use_recall')" :label="$t('settings.recall')" @update:model-value="setOv('use_recall', $event)">
          <template #action>
            <OverrideReset :overridden="overridden('use_recall')" @use-global="reset('use_recall')" />
          </template>
        </UiSwitch>

        <UiDisclosure>
          <template #title><span class="text-muted">{{ $t('settings.advanced') }}</span></template>
          <UiSwitch
            :model-value="eff('use_cache')"
            :label="$t('settings.cache')"
            :help="cacheSupported ? $t('settings.cacheHelp') : $t('settings.cacheUnsupported', { model: eff('model') })"
            :disabled="!cacheSupported"
            @update:model-value="setOv('use_cache', $event)"
          >
            <template #action>
              <OverrideReset :overridden="overridden('use_cache')" @use-global="reset('use_cache')" />
            </template>
          </UiSwitch>
        </UiDisclosure>
      </TabsContent>

      <TabsContent value="tools" class="space-y-3 outline-none">
        <UiSwitch :model-value="eff('tools_enabled')" :label="$t('settings.toolsEnabled')" :help="$t('settings.toolsHelp')" :disabled="!toolsSupported" @update:model-value="setOv('tools_enabled', $event)">
          <template #action>
            <OverrideReset :overridden="overridden('tools_enabled')" @use-global="reset('tools_enabled')" />
          </template>
        </UiSwitch>
        <UiSwitch :model-value="eff('tool_web_search')" :label="$t('settings.toolWebSearch')" :help="$t('settings.toolWebSearchHelp')" :disabled="!eff('tools_enabled') || !toolsSupported" @update:model-value="setOv('tool_web_search', $event)">
          <template #action>
            <OverrideReset :overridden="overridden('tool_web_search')" @use-global="reset('tool_web_search')" />
          </template>
        </UiSwitch>
        <UiSwitch :model-value="eff('tool_fetch_url')" :label="$t('settings.toolFetchUrl')" :help="$t('settings.toolFetchUrlHelp')" :disabled="!eff('tools_enabled') || !toolsSupported" @update:model-value="setOv('tool_fetch_url', $event)">
          <template #action>
            <OverrideReset :overridden="overridden('tool_fetch_url')" @use-global="reset('tool_fetch_url')" />
          </template>
        </UiSwitch>
        <UiSwitch :model-value="eff('tool_datetime')" :label="$t('settings.toolDatetime')" :disabled="!eff('tools_enabled') || !toolsSupported" @update:model-value="setOv('tool_datetime', $event)">
          <template #action>
            <OverrideReset :overridden="overridden('tool_datetime')" @use-global="reset('tool_datetime')" />
          </template>
        </UiSwitch>
        <UiSwitch :model-value="eff('tool_calculator')" :label="$t('settings.toolCalculator')" :disabled="!eff('tools_enabled') || !toolsSupported" @update:model-value="setOv('tool_calculator', $event)">
          <template #action>
            <OverrideReset :overridden="overridden('tool_calculator')" @use-global="reset('tool_calculator')" />
          </template>
        </UiSwitch>
        <UiSwitch :model-value="eff('tool_random')" :label="$t('settings.toolRandom')" :disabled="!eff('tools_enabled') || !toolsSupported" @update:model-value="setOv('tool_random', $event)">
          <template #action>
            <OverrideReset :overridden="overridden('tool_random')" @use-global="reset('tool_random')" />
          </template>
        </UiSwitch>
        <div v-if="eff('tools_enabled')" class="border-t border-edge pt-3">
          <span class="mb-1 block text-muted">{{ $t('settings.toolLimits') }}</span>
          <div class="flex gap-2">
            <div class="flex-1">
              <div class="mb-1 flex items-center justify-between text-muted">
                <span>{{ $t('settings.toolMaxRounds') }}</span>
                <OverrideReset :overridden="overridden('tool_max_rounds')" @use-global="reset('tool_max_rounds')" />
              </div>
              <UiNumberField :model-value="eff('tool_max_rounds')" :label="$t('settings.toolMaxRounds')" :min="1" @update:model-value="setOv('tool_max_rounds', $event)" />
            </div>
            <div class="flex-1">
              <div class="mb-1 flex items-center justify-between text-muted">
                <span>{{ $t('settings.toolMaxCalls') }}</span>
                <OverrideReset :overridden="overridden('tool_max_calls')" @use-global="reset('tool_max_calls')" />
              </div>
              <UiNumberField :model-value="eff('tool_max_calls')" :label="$t('settings.toolMaxCalls')" :min="1" @update:model-value="setOv('tool_max_calls', $event)" />
            </div>
          </div>
        </div>
      </TabsContent>

      <TabsContent value="research" class="space-y-3 outline-none">
        <div v-for="field in RESEARCH_MODEL_FIELDS" :key="field.key">
          <div class="mb-1 flex items-center justify-between text-muted">
            <span>{{ $t(field.labelKey) }}</span>
            <OverrideReset :overridden="overridden(field.key)" @use-global="reset(field.key)" />
          </div>
          <ModelSelect :model-value="eff(field.key)" :label="$t(field.labelKey)" @update:model-value="setOv(field.key, $event)" />
        </div>

        <div>
          <div class="mb-1 flex items-center justify-between text-muted">
            <span>{{ $t('research.sourcesPerQuestion') }}</span>
            <OverrideReset :overridden="overridden('research_depth')" @use-global="reset('research_depth')" />
          </div>
          <UiNumberField :model-value="eff('research_depth')" :label="$t('research.sourcesPerQuestion')" :min="1" :max="12" @update:model-value="setOv('research_depth', $event)" />
        </div>

        <div>
          <div class="mb-1 flex items-center justify-between text-muted">
            <span>{{ (eff('research_min_sources') ?? 8) }} · {{ (eff('research_max_sources') ?? 24) }}</span>
            <OverrideReset :overridden="overridden('research_min_sources') || overridden('research_max_sources')" @use-global="reset('research_min_sources'); reset('research_max_sources')" />
          </div>
          <UiSlider
            :model-value="[eff('research_min_sources') ?? 8, eff('research_max_sources') ?? 24]"
            :label="$t('common.decrease')"
            :second-label="$t('common.increase')"
            :min="8"
            :max="300"
            :step="1"
            @update:model-value="setOv('research_min_sources', $event[0]); setOv('research_max_sources', $event[1])"
          />
        </div>
      </TabsContent>

      <TabsContent value="data" class="space-y-3 outline-none">
        <div class="flex gap-2">
          <UiButton class="flex-1" @click="downloadExport(convo.id)">{{ $t('sidebar.exportConversation') }}</UiButton>
          <UiButton v-if="convo.isTemplate" class="flex-1" @click="newFromTemplate">{{ $t('sidebar.newFromTemplate') }}</UiButton>
          <UiButton v-else class="flex-1" @click="saveTemplate">{{ $t('settings.saveTemplate') }}</UiButton>
        </div>

        <div>
          <label class="mb-1 block text-muted">{{ $t('transfer.heading') }}</label>
          <TransferControls scope="conversation" :convo-id="convo.id" :show-retrieve="false" />
        </div>

        <div class="border-t border-edge pt-3">
          <UiButton variant="danger" @click="remove">
            {{ convo.isTemplate ? $t('sidebar.deleteTemplate') : $t('common.delete') }}
          </UiButton>
        </div>
      </TabsContent>
    </TabsRoot>
  </div>
</template>
