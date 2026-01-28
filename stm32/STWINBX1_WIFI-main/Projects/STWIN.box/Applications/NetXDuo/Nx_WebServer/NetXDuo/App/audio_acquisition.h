#ifndef AUDIO_ACQUISITION_H
#define AUDIO_ACQUISITION_H

#include <stdint.h>
#include "tx_api.h"
#include "STWIN.box_audio.h"

/* Audio configuration */
#define AUDIO_SAMPLE_RATE       16000
#define AUDIO_BUFFER_SIZE       512
#define AUDIO_CHANNELS          1

/* Audio acquisition status */
typedef enum {
  AUDIO_OK = 0,
  AUDIO_ERROR,
  AUDIO_BUSY
} AudioStatus_t;

/* Audio buffer structure */
typedef struct {
  int16_t data[AUDIO_BUFFER_SIZE];
  uint32_t size;
  uint8_t ready;
} AudioBuffer_t;

/* Function prototypes */
AudioStatus_t Audio_Init(void);
AudioStatus_t Audio_Start(void);
AudioStatus_t Audio_Stop(void);
AudioStatus_t Audio_GetBuffer(AudioBuffer_t *buffer);
uint8_t Audio_IsBufferReady(void);

#endif /* AUDIO_ACQUISITION_H */
