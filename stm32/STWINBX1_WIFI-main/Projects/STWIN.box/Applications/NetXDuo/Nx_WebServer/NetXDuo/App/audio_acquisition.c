#include "audio_acquisition.h"
#include "STWIN.box_audio.h"
#include <string.h>

/* Private variables */
static AudioBuffer_t audioBuffer;
static uint8_t audioInitialized = 0;
static uint16_t bspAudioBuffer[AUDIO_BUFFER_SIZE * 2];  /* Double buffer for BSP */
static volatile uint8_t bufferReady = 0;

/**
 * @brief Initialize audio acquisition system using BSP
 * @retval AudioStatus_t
 */
AudioStatus_t Audio_Init(void)
{
  BSP_AUDIO_Init_t audioInit;
  
  if (audioInitialized) {
    return AUDIO_OK;
  }

  /* Initialize audio buffer */
  memset(&audioBuffer, 0, sizeof(AudioBuffer_t));
  audioBuffer.size = AUDIO_BUFFER_SIZE;
  audioBuffer.ready = 0;

  /* Configure BSP Audio Init structure */
  audioInit.Device = ONBOARD_ANALOG_MIC_MASK;  /* Use analog microphone */
  audioInit.SampleRate = AUDIO_FREQUENCY_16K;   /* 16kHz sample rate */
  audioInit.BitsPerSample = AUDIO_RESOLUTION_16b;
  audioInit.ChannelsNbr = 1;                    /* Mono */
  audioInit.Volume = 64;                        /* Default volume */

  /* Initialize BSP Audio Input
   * Analog Mic is on GPIOC Pin 1 (ADC1_IN2)
   * Uses MDF1_Filter0 with ADC interface
   */
  if (BSP_AUDIO_IN_Init(0, &audioInit) != BSP_ERROR_NONE) {
    return AUDIO_ERROR;
  }

  audioInitialized = 1;
  return AUDIO_OK;
}

/**
 * @brief Start audio acquisition
 * @retval AudioStatus_t
 */
AudioStatus_t Audio_Start(void)
{
  if (!audioInitialized) {
    return AUDIO_ERROR;
  }

  /* Start BSP audio recording */
  if (BSP_AUDIO_IN_Record(0, (uint8_t*)bspAudioBuffer, AUDIO_BUFFER_SIZE * 2) != BSP_ERROR_NONE) {
    return AUDIO_ERROR;
  }

  return AUDIO_OK;
}

/**
 * @brief Stop audio acquisition
 * @retval AudioStatus_t
 */
AudioStatus_t Audio_Stop(void)
{
  if (!audioInitialized) {
    return AUDIO_ERROR;
  }

  /* Stop BSP audio recording */
  if (BSP_AUDIO_IN_Stop(0) != BSP_ERROR_NONE) {
    return AUDIO_ERROR;
  }

  audioBuffer.ready = 0;
  return AUDIO_OK;
}

/**
 * @brief Get audio buffer if ready
 * @param buffer Pointer to buffer structure to fill
 * @retval AudioStatus_t
 */
AudioStatus_t Audio_GetBuffer(AudioBuffer_t *buffer)
{
  if (!audioInitialized || buffer == NULL) {
    return AUDIO_ERROR;
  }

  if (!audioBuffer.ready) {
    return AUDIO_BUSY;
  }

  /* Copy buffer data */
  memcpy(buffer, &audioBuffer, sizeof(AudioBuffer_t));
  
  /* Mark as consumed */
  audioBuffer.ready = 0;

  return AUDIO_OK;
}

/**
 * @brief Check if audio buffer is ready
 * @retval 1 if ready, 0 otherwise
 */
uint8_t Audio_IsBufferReady(void)
{
  return audioBuffer.ready;
}

/**
 * @brief BSP Audio Transfer Complete callback (called from BSP)
 * @param Instance Audio instance (0)
 */
void BSP_AUDIO_IN_TransferComplete_CallBack(uint32_t Instance)
{
  if (Instance == 0) {
    /* Copy second half of buffer */
    for (uint32_t i = 0; i < AUDIO_BUFFER_SIZE; i++) {
      audioBuffer.data[i] = (int16_t)bspAudioBuffer[i + AUDIO_BUFFER_SIZE];
    }
    audioBuffer.ready = 1;
  }
}

/**
 * @brief BSP Audio Half Transfer Complete callback (called from BSP)
 * @param Instance Audio instance (0)
 */
void BSP_AUDIO_IN_HalfTransfer_CallBack(uint32_t Instance)
{
  if (Instance == 0) {
    /* Copy first half of buffer */
    for (uint32_t i = 0; i < AUDIO_BUFFER_SIZE; i++) {
      audioBuffer.data[i] = (int16_t)bspAudioBuffer[i];
    }
    audioBuffer.ready = 1;
  }
}

/**
 * @brief BSP Audio Error callback
 * @param Instance Audio instance (0)
 */
void BSP_AUDIO_IN_Error_CallBack(uint32_t Instance)
{
  if (Instance == 0) {
    /* Handle error - could set an error flag here */
    audioBuffer.ready = 0;
  }
}
