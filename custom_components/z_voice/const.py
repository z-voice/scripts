"""Constants for z-voice."""

from __future__ import annotations

from typing import Final

DOMAIN: Final = "z_voice"
ENTRY_TITLE: Final = "z-voice scripts"

# Command groups that can be switched on and off in the options flow.
GROUP_FAN: Final = "fan"
GROUP_VOLUME: Final = "volume"
GROUP_LIGHTS: Final = "lights"
GROUP_TIMED: Final = "timed"
GROUP_WEATHER: Final = "weather"
GROUP_REMINDERS: Final = "reminders"
GROUP_PHONE: Final = "phone"
GROUP_MEDIA: Final = "media"
GROUP_LIST: Final = "shopping_list"
GROUP_ALARMS: Final = "alarms"
GROUP_TIME: Final = "time_date"

GROUPS: Final = (
    GROUP_FAN,
    GROUP_VOLUME,
    GROUP_LIGHTS,
    GROUP_TIMED,
    GROUP_WEATHER,
    GROUP_TIME,
    GROUP_REMINDERS,
    GROUP_ALARMS,
    GROUP_PHONE,
    GROUP_MEDIA,
    GROUP_LIST,
)

# Intent names, and the group each one belongs to.
INTENT_FAN_SPEED: Final = "ZVoiceFanSpeed"
INTENT_FAN_STEP: Final = "ZVoiceFanStep"
INTENT_VOLUME_SET: Final = "ZVoiceVolumeSet"
INTENT_VOLUME_STEP: Final = "ZVoiceVolumeStep"
INTENT_VOLUME_MUTE: Final = "ZVoiceVolumeMute"
INTENT_LIGHT_STEP: Final = "ZVoiceLightStep"
INTENT_TIMED_ACTION: Final = "ZVoiceTimedAction"
INTENT_WEATHER: Final = "ZVoiceWeather"
INTENT_TIME: Final = "ZVoiceTime"
INTENT_DATE: Final = "ZVoiceDate"
INTENT_REMINDER: Final = "ZVoiceReminder"
INTENT_REMINDER_LIST: Final = "ZVoiceReminderList"
INTENT_REMINDER_CANCEL: Final = "ZVoiceReminderCancel"
INTENT_ALARM_SET: Final = "ZVoiceAlarmSet"
INTENT_ALARM_STOP: Final = "ZVoiceAlarmStop"
INTENT_ALARM_CANCEL: Final = "ZVoiceAlarmCancel"
INTENT_ALARM_LIST: Final = "ZVoiceAlarmList"
INTENT_MEDIA_MOVE: Final = "ZVoiceMediaMove"
INTENT_FIND_PHONE: Final = "ZVoiceFindPhone"
INTENT_MEDIA_CONTROL: Final = "ZVoiceMediaControl"
INTENT_WHATS_PLAYING: Final = "ZVoiceWhatsPlaying"
INTENT_SLEEP_TIMER: Final = "ZVoiceSleepTimer"
INTENT_LIST_ADD: Final = "ZVoiceListAdd"
INTENT_LIST_READ: Final = "ZVoiceListRead"

INTENT_GROUPS: Final = {
    INTENT_FAN_SPEED: GROUP_FAN,
    INTENT_FAN_STEP: GROUP_FAN,
    INTENT_VOLUME_SET: GROUP_VOLUME,
    INTENT_VOLUME_STEP: GROUP_VOLUME,
    INTENT_VOLUME_MUTE: GROUP_VOLUME,
    INTENT_LIGHT_STEP: GROUP_LIGHTS,
    INTENT_TIMED_ACTION: GROUP_TIMED,
    INTENT_WEATHER: GROUP_WEATHER,
    INTENT_TIME: GROUP_TIME,
    INTENT_DATE: GROUP_TIME,
    INTENT_REMINDER: GROUP_REMINDERS,
    INTENT_REMINDER_LIST: GROUP_REMINDERS,
    INTENT_REMINDER_CANCEL: GROUP_REMINDERS,
    INTENT_ALARM_SET: GROUP_ALARMS,
    INTENT_ALARM_STOP: GROUP_ALARMS,
    INTENT_ALARM_CANCEL: GROUP_ALARMS,
    INTENT_ALARM_LIST: GROUP_ALARMS,
    INTENT_MEDIA_MOVE: GROUP_MEDIA,
    INTENT_FIND_PHONE: GROUP_PHONE,
    INTENT_MEDIA_CONTROL: GROUP_MEDIA,
    INTENT_WHATS_PLAYING: GROUP_MEDIA,
    INTENT_SLEEP_TIMER: GROUP_MEDIA,
    INTENT_LIST_ADD: GROUP_LIST,
    INTENT_LIST_READ: GROUP_LIST,
}

# Option keys.
CONF_FAN_LOW: Final = "fan_low"
CONF_FAN_MEDIUM: Final = "fan_medium"
CONF_FAN_HIGH: Final = "fan_high"
CONF_DIM_STEP: Final = "dim_step"
CONF_BRIGHTEN_STEP: Final = "brighten_step"
CONF_VOLUME_STEP: Final = "volume_step"
CONF_WEATHER_ENTITY: Final = "weather_entity"
CONF_TODO_ENTITY: Final = "todo_entity"
CONF_DEFAULT_PHONE: Final = "default_phone"
CONF_PHONE_OWNERS: Final = "phone_owners"
CONF_TTS_ENTITY: Final = "tts_entity"
CONF_ALARM_RING_MINUTES: Final = "alarm_ring_minutes"
CONF_SNOOZE_MINUTES: Final = "snooze_minutes"

DEFAULTS: Final = {
    CONF_FAN_LOW: 33,
    CONF_FAN_MEDIUM: 66,
    CONF_FAN_HIGH: 100,
    CONF_DIM_STEP: 25,
    CONF_BRIGHTEN_STEP: 25,
    CONF_VOLUME_STEP: 1,
    CONF_ALARM_RING_MINUTES: 10,
    CONF_SNOOZE_MINUTES: 9,
}

# Where Home Assistant's default conversation agent reads custom sentences.
CUSTOM_SENTENCES_DIR: Final = "custom_sentences"
SENTENCES_LANGUAGE: Final = "en"
SENTENCES_FILE: Final = "z_voice.yaml"
SENTENCES_MARKER: Final = "# Managed by the z-voice integration."

STORAGE_KEY: Final = f"{DOMAIN}.reminders"
ALARM_STORAGE_KEY: Final = f"{DOMAIN}.alarms"
STORAGE_VERSION: Final = 1
