#ifndef FEATURE_EXTRACTION_H
#define FEATURE_EXTRACTION_H

#include <stdint.h>
#include <math.h>

/* FFT configuration */
#define FFT_SIZE            256
#define NUM_FFT_BANDS       8   /* Number of frequency bands to extract */

/* Feature structure */
typedef struct {
  float rms;                        /* Root Mean Square */
  float peak;                       /* Peak amplitude */
  float zcr;                        /* Zero Crossing Rate */
  float fft_bands[NUM_FFT_BANDS];   /* FFT frequency bands */
} AudioFeatures_t;

/* Function prototypes */
void Features_ExtractRMS(int16_t *data, uint32_t size, float *rms);
void Features_ExtractPeak(int16_t *data, uint32_t size, float *peak);
void Features_ExtractZCR(int16_t *data, uint32_t size, float *zcr);
void Features_ExtractFFTBands(int16_t *data, uint32_t size, float *bands);
void Features_ExtractAll(int16_t *data, uint32_t size, AudioFeatures_t *features);

#endif /* FEATURE_EXTRACTION_H */
