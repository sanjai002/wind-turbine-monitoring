/**
******************************************************************************
* @file    STWIN.box_conf.h
* @author  SRA
* @brief   This file contains definitions for the components bus interfaces
******************************************************************************
* @attention
*
* Copyright (c) 2023 STMicroelectronics.
* All rights reserved.
*
* This software is licensed under terms that can be found in the LICENSE file
* in the root directory of this software component.
* If no LICENSE file comes with this software, it is provided AS-IS.
*
******************************************************************************
*/

/* Define to prevent recursive inclusion -------------------------------------*/
#ifndef STWIN_BOX_CONF_H__
#define STWIN_BOX_CONF_H__

#ifdef __cplusplus
extern "C" {
#endif

/* Includes ------------------------------------------------------------------*/
#include "stm32u5xx_hal.h"
#include "STWIN.box_bus.h"
#include "STWIN.box_errno.h"

/* Audio Configuration -------------------------------------------------------*/
/* Analog and digital microphones */
#define ONBOARD_ANALOG_MIC          1
#define ONBOARD_DIGITAL_MIC         0

/* Audio sampling frequency */
#define AUDIO_IN_SAMPLING_FREQUENCY 16000

/* Audio channels */
#define AUDIO_IN_CHANNELS           1

/* Audio volume */
#define AUDIO_VOLUME_INPUT          64U
#define BSP_AUDIO_IN_INSTANCE       1U
#define BSP_AUDIO_IN_IT_PRIORITY    6U

/* Number of milliseconds per interrupt */
#define N_MS_PER_INTERRUPT          1U


/* SD card interrupt priority */
#define BSP_SD_IT_PRIORITY            14U  /* Default is lowest priority level */
#define BSP_SD_RX_IT_PRIORITY         14U  /* Default is lowest priority level */
#define BSP_SD_TX_IT_PRIORITY         15U  /* Default is lowest priority level */


/* Define 1 to use already implemented callback; 0 to implement callback
   into an application file */

#define USE_BC_TIM_IRQ_CALLBACK         0U
#define USE_BC_GPIO_IRQ_HANDLER         1U
#define USE_BC_GPIO_IRQ_CALLBACK        1U

  
#ifdef __cplusplus
}
#endif

#endif /* STWIN_BOX_CONF_H__*/

/************************ (C) COPYRIGHT STMicroelectronics *****END OF FILE****/

