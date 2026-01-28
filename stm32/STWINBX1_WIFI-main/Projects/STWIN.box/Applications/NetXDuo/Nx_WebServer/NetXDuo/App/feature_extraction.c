#include "feature_extraction.h"
#include <string.h>
#include <stdlib.h>

/* Simple FFT implementation (or use CMSIS-DSP arm_rfft_fast_f32) */
#include "arm_math.h"

/* Private variables for FFT */
static arm_rfft_fast_instance_f32 fft_instance;
static float fft_input[FFT_SIZE];
static float fft_output[FFT_SIZE];
static uint8_t fft_initialized = 0;

/**
 * @brief Extract RMS (Root Mean Square) from audio data
 * @param data Audio samples
 * @param size Number of samples
 * @param rms Output RMS value
 */
void Features_ExtractRMS(int16_t *data, uint32_t size, float *rms)
{
  float sum = 0.0f;
  
  for (uint32_t i = 0; i < size; i++) {
    float sample = (float)data[i] / 32768.0f;  /* Normalize to -1.0 to 1.0 */
    sum += sample * sample;
  }
  
  *rms = sqrtf(sum / (float)size);
}

/**
 * @brief Extract Peak amplitude from audio data
 * @param data Audio samples
 * @param size Number of samples
 * @param peak Output peak value
 */
void Features_ExtractPeak(int16_t *data, uint32_t size, float *peak)
{
  int16_t max_val = 0;
  
  for (uint32_t i = 0; i < size; i++) {
    int16_t abs_val = abs(data[i]);
    if (abs_val > max_val) {
      max_val = abs_val;
    }
  }
  
  *peak = (float)max_val / 32768.0f;  /* Normalize to 0.0 to 1.0 */
}

/**
 * @brief Extract Zero Crossing Rate from audio data
 * @param data Audio samples
 * @param size Number of samples
 * @param zcr Output ZCR value
 */
void Features_ExtractZCR(int16_t *data, uint32_t size, float *zcr)
{
  uint32_t zero_crossings = 0;
  
  for (uint32_t i = 1; i < size; i++) {
    if ((data[i] >= 0 && data[i-1] < 0) || (data[i] < 0 && data[i-1] >= 0)) {
      zero_crossings++;
    }
  }
  
  *zcr = (float)zero_crossings / (float)(size - 1);
}

/**
 * @brief Extract FFT frequency bands from audio data
 * @param data Audio samples
 * @param size Number of samples
 * @param bands Output FFT band energies
 */
void Features_ExtractFFTBands(int16_t *data, uint32_t size, float *bands)
{
  /* Initialize FFT if not done */
  if (!fft_initialized) {
    arm_rfft_fast_init_f32(&fft_instance, FFT_SIZE);
    fft_initialized = 1;
  }
  
  /* Prepare input data (pad or truncate to FFT_SIZE) */
  memset(fft_input, 0, sizeof(fft_input));
  uint32_t samples_to_copy = (size < FFT_SIZE) ? size : FFT_SIZE;
  
  for (uint32_t i = 0; i < samples_to_copy; i++) {
    fft_input[i] = (float)data[i] / 32768.0f;  /* Normalize */
  }
  
  /* Apply Hamming window */
  for (uint32_t i = 0; i < FFT_SIZE; i++) {
    float window = 0.54f - 0.46f * cosf(2.0f * PI * i / (FFT_SIZE - 1));
    fft_input[i] *= window;
  }
  
  /* Perform FFT */
  arm_rfft_fast_f32(&fft_instance, fft_input, fft_output, 0);
  
  /* Calculate magnitude spectrum */
  float magnitude[FFT_SIZE / 2];
  for (uint32_t i = 0; i < FFT_SIZE / 2; i++) {
    float real = fft_output[2 * i];
    float imag = fft_output[2 * i + 1];
    magnitude[i] = sqrtf(real * real + imag * imag);
  }
  
  /* Divide spectrum into frequency bands */
  uint32_t bin_per_band = (FFT_SIZE / 2) / NUM_FFT_BANDS;
  
  for (uint32_t band = 0; band < NUM_FFT_BANDS; band++) {
    float band_energy = 0.0f;
    uint32_t start_bin = band * bin_per_band;
    uint32_t end_bin = (band + 1) * bin_per_band;
    
    for (uint32_t bin = start_bin; bin < end_bin; bin++) {
      band_energy += magnitude[bin];
    }
    
    bands[band] = band_energy / (float)bin_per_band;
  }
}

/**
 * @brief Extract all features from audio data
 * @param data Audio samples
 * @param size Number of samples
 * @param features Output features structure
 */
void Features_ExtractAll(int16_t *data, uint32_t size, AudioFeatures_t *features)
{
  if (features == NULL || data == NULL || size == 0) {
    return;
  }
  
  Features_ExtractRMS(data, size, &features->rms);
  Features_ExtractPeak(data, size, &features->peak);
  Features_ExtractZCR(data, size, &features->zcr);
  Features_ExtractFFTBands(data, size, features->fft_bands);
}
