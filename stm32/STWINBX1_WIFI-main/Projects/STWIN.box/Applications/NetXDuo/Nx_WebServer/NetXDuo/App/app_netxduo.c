#include "app_netxduo.h"
#include "app_azure_rtos.h"
#include "nx_udp.h"
#include "STWIN.box_audio.h"
#include <stdio.h>
#include <string.h>
#include <math.h>

/* ThreadX objects */
TX_THREAD    AppMainThread;
TX_SEMAPHORE IpSemaphore;

/* NetX objects */
NX_IP          nx_ip;
NX_DHCP        nx_dhcp_client;
NX_PACKET_POOL nx_app_pool;

/* UDP objects */
NX_UDP_SOCKET  UdpSocket;
NX_PACKET     *UdpPacket;

/* Network info */
ULONG IpAddress;
ULONG NetMask;

/* Node configuration */
#define NODE_ID  0x01  /* Unique node identifier */

/* Audio status codes */
#define AUDIO_OK     0
#define AUDIO_ERROR  1
#define AUDIO_BUSY   2

/* Audio configuration */
#define AUDIO_SAMPLE_RATE       AUDIO_IN_SAMPLING_FREQUENCY
#define AUDIO_BUFFER_SIZE       1024
/* Send smaller UDP payloads to avoid IP fragmentation/MTU issues.
 * Receiver can re-assemble multiple packets into a larger analysis window.
 */
#define AUDIO_UDP_SAMPLES       512
#define AUDIO_CHANNELS          1
/* BSP audio callbacks provide 1ms chunks at 16kHz => 16 samples per callback. */
#define BSP_AUDIO_CHUNK_SAMPLES   16U
#define BSP_AUDIO_DMA_SAMPLES     (BSP_AUDIO_CHUNK_SAMPLES * 2U)

/* Audio buffer structure */
typedef struct {
  int16_t data[AUDIO_BUFFER_SIZE];
  uint32_t size;
  volatile uint8_t ready;
} AudioBuffer_t;

/* Raw audio packet header (packed binary format) */
typedef struct __attribute__((packed)) {
  uint8_t  node_id;       /* Node identifier */
  uint8_t  packet_type;   /* 0x01 = raw samples */
  uint16_t sequence;      /* Packet sequence number */
  uint16_t sample_rate;   /* Sample rate */
  uint16_t sample_count;  /* Number of int16 samples appended after this header */
} AudioDataHeader_t;

/* Audio acquisition variables */
static AudioBuffer_t audioBuffer;
static uint8_t audioInitialized = 0;
static uint16_t bspAudioBuffer[BSP_AUDIO_DMA_SAMPLES];  /* Small DMA buffer: half/full callbacks == chunk */

static volatile ULONG audio_half_cb_count = 0;
static volatile ULONG audio_full_cb_count = 0;
static volatile ULONG audio_err_cb_count  = 0;
static volatile uint32_t audio_accum_index = 0;

static void Audio_AccumulateChunk(const uint16_t *src, uint32_t n)
{
  if (audioBuffer.ready) {
    return;
  }

  for (uint32_t i = 0; i < n; i++) {
    audioBuffer.data[audio_accum_index++] = (int16_t)src[i];
    if (audio_accum_index >= AUDIO_BUFFER_SIZE) {
      audio_accum_index = 0;
      audioBuffer.ready = 1;
      break;
    }
  }
}

static VOID App_Main_Thread_Entry(ULONG thread_input);
static VOID ip_address_change_notify_callback(NX_IP *ip_instance, VOID *ptr);

/* NetX memory pointers (allocated from nx byte pool) */
static UCHAR *nx_packet_pool_memory;
static UCHAR *nx_ip_thread_stack;
static UCHAR *nx_arp_cache_memory;
static UCHAR *app_thread_stack;

/* Audio acquisition functions */
static int Audio_Init(void)
{
  BSP_AUDIO_Init_t audioInit;

  if (audioInitialized) {
    return AUDIO_OK;
  }

  memset(&audioBuffer, 0, sizeof(AudioBuffer_t));
  audioBuffer.size = AUDIO_BUFFER_SIZE;
  audioBuffer.ready = 0;

  audioInit.Device = ONBOARD_ANALOG_MIC_MASK;
  audioInit.SampleRate = AUDIO_IN_SAMPLING_FREQUENCY;
  audioInit.BitsPerSample = AUDIO_RESOLUTION_16b;
  audioInit.ChannelsNbr = AUDIO_IN_CHANNELS;
  audioInit.Volume = AUDIO_VOLUME_INPUT;

  if (BSP_AUDIO_IN_Init(0, &audioInit) != BSP_ERROR_NONE) {
    return AUDIO_ERROR;
  }

  audioInitialized = 1;
  return AUDIO_OK;
}

static int Audio_Start(void)
{
  if (!audioInitialized) {
    return AUDIO_ERROR;
  }

  /* Quick sanity: check MDF/DMA wiring for onboard analog mic filter. */
  printf("Audio_Start: AMic MDF=%p hdma=%p\r\n", (void*)&AMic_OnBoard_MDFFilter, (void*)AMic_OnBoard_MDFFilter.hdma);
  if (AMic_OnBoard_MDFFilter.hdma != NULL)
  {
    printf("Audio_Start: hdma Mode=0x%lx LinkedListQueue=%p\r\n",
           (unsigned long)AMic_OnBoard_MDFFilter.hdma->Mode,
           (void*)AMic_OnBoard_MDFFilter.hdma->LinkedListQueue);
    if (AMic_OnBoard_MDFFilter.hdma->LinkedListQueue != NULL)
    {
      printf("Audio_Start: LL Head=%p\r\n", (void*)AMic_OnBoard_MDFFilter.hdma->LinkedListQueue->Head);
    }
  }

  printf("Audio_Start: calling BSP_AUDIO_IN_Record...\r\n");
  /* BSP expects number of BYTES. Use sizeof() to avoid unit mistakes. */
  int32_t ret = BSP_AUDIO_IN_Record(0, (uint8_t*)bspAudioBuffer, sizeof(bspAudioBuffer));
  printf("Audio_Start: BSP_AUDIO_IN_Record ret=%ld\r\n", (long)ret);
  if (ret != BSP_ERROR_NONE) {
    return AUDIO_ERROR;
  }

  return AUDIO_OK;
}

static int Audio_GetBuffer(AudioBuffer_t *buffer)
{
  if (!audioInitialized || buffer == NULL) {
    return 1;  /* AUDIO_ERROR */
  }

  if (!audioBuffer.ready) {
    return 2;  /* AUDIO_BUSY */
  }

  memcpy(buffer, &audioBuffer, sizeof(AudioBuffer_t));
  audioBuffer.ready = 0;

  return 0;  /* AUDIO_OK */
}

static uint8_t Audio_IsBufferReady(void)
{
  return audioBuffer.ready;
}


/* BSP Audio callbacks */
void BSP_AUDIO_IN_TransferComplete_CallBack(uint32_t Instance)
{
  (void)Instance;
  audio_full_cb_count++;

  if (audioBuffer.ready) {
    return; /* drop if consumer hasn't taken previous window yet */
  }

  /* BSP writes one chunk into pBuff; always consume from start of buffer. */
  Audio_AccumulateChunk(&bspAudioBuffer[0], BSP_AUDIO_CHUNK_SAMPLES);
}

void BSP_AUDIO_IN_HalfTransfer_CallBack(uint32_t Instance)
{
  (void)Instance;
  audio_half_cb_count++;

  if (audioBuffer.ready) {
    return; /* drop if consumer hasn't taken previous window yet */
  }

  /* BSP writes one chunk into pBuff; always consume from start of buffer. */
  Audio_AccumulateChunk(&bspAudioBuffer[0], BSP_AUDIO_CHUNK_SAMPLES);
}

void BSP_AUDIO_IN_Error_CallBack(uint32_t Instance)
{
  (void)Instance;
  audio_err_cb_count++;
  audioBuffer.ready = 0;
  audio_accum_index = 0;
}

UINT MX_NetXDuo_Init(VOID *memory_ptr)
{
  TX_BYTE_POOL *byte_pool = (TX_BYTE_POOL *)memory_ptr;
  UINT status;

  if (byte_pool == NULL)
  {
    return NX_PTR_ERROR;
  }

  /* Initialize the NetX system. */
  nx_system_initialize();

  /* Create packet pool used by NetX Duo. */
  status = tx_byte_allocate(byte_pool, (VOID **)&nx_packet_pool_memory, NX_PACKET_POOL_SIZE, TX_NO_WAIT);
  if (status != TX_SUCCESS)
  {
    return NX_NOT_SUCCESSFUL;
  }

  status = nx_packet_pool_create(&nx_app_pool, "NetX App Packet Pool", PAYLOAD_SIZE,
                                 nx_packet_pool_memory, NX_PACKET_POOL_SIZE);
  if (status != NX_SUCCESS)
  {
    return status;
  }

  /* Create IP instance. */
  status = tx_byte_allocate(byte_pool, (VOID **)&nx_ip_thread_stack, THREAD_MEMORY_SIZE, TX_NO_WAIT);
  if (status != TX_SUCCESS)
  {
    return NX_NOT_SUCCESSFUL;
  }

  status = nx_ip_create(&nx_ip, "NetX IP Instance",
                        IP_ADDRESS(0, 0, 0, 0),
                        IP_ADDRESS(0, 0, 0, 0),
                        &nx_app_pool,
                        nx_driver_emw3080_entry,
                        nx_ip_thread_stack,
                        THREAD_MEMORY_SIZE,
                        DEFAULT_PRIORITY);
  if (status != NX_SUCCESS)
  {
    return status;
  }

  /* Enable ARP + ICMP. */
  status = tx_byte_allocate(byte_pool, (VOID **)&nx_arp_cache_memory, ARP_MEMORY_SIZE, TX_NO_WAIT);
  if (status != TX_SUCCESS)
  {
    return NX_NOT_SUCCESSFUL;
  }

  status = nx_arp_enable(&nx_ip, nx_arp_cache_memory, ARP_MEMORY_SIZE);
  if (status != NX_SUCCESS)
  {
    return status;
  }

  status = nx_icmp_enable(&nx_ip);
  if (status != NX_SUCCESS)
  {
    return status;
  }

  /* Create DHCP client (started later in the thread). */
  status = nx_dhcp_create(&nx_dhcp_client, &nx_ip, "DHCP Client");
  if (status != NX_SUCCESS)
  {
    return status;
  }

  /* Sync primitive used to wait for IP. */
  tx_semaphore_create(&IpSemaphore, "IP Semaphore", 0);

  /* Create the application thread with a real stack allocation. */
  status = tx_byte_allocate(byte_pool, (VOID **)&app_thread_stack, 8192, TX_NO_WAIT);
  if (status != TX_SUCCESS)
  {
    return NX_NOT_SUCCESSFUL;
  }

  status = tx_thread_create(&AppMainThread,
                            "Audio UDP Thread",
                            App_Main_Thread_Entry,
                            0,
                            app_thread_stack,
                            8192,
                            DEFAULT_MAIN_PRIORITY,
                            DEFAULT_MAIN_PRIORITY,
                            TX_NO_TIME_SLICE,
                            TX_AUTO_START);
  if (status != TX_SUCCESS)
  {
    return NX_NOT_SUCCESSFUL;
  }

  return NX_SUCCESS;
}

static VOID ip_address_change_notify_callback(NX_IP *ip_instance, VOID *ptr)
{
  NX_PARAMETER_NOT_USED(ip_instance);
  NX_PARAMETER_NOT_USED(ptr);
  tx_semaphore_put(&IpSemaphore);
}

static VOID App_Main_Thread_Entry(ULONG thread_input)
{
  NX_PARAMETER_NOT_USED(thread_input);

  AudioBuffer_t audioBuffer;
  AudioDataHeader_t hdr;
  uint16_t sequence_number = 0;
  ULONG last_status_tick = 0;
  ULONG packets_sent = 0;
  
  printf("Audio ready (size=%d samples)\r\n", AUDIO_BUFFER_SIZE);
    printf("Audio cfg: DeviceMask=0x%08lx Channels=%lu SampleRate=%lu\r\n",
      (unsigned long)ONBOARD_ANALOG_MIC_MASK,
      (unsigned long)AUDIO_IN_CHANNELS,
      (unsigned long)AUDIO_IN_SAMPLING_FREQUENCY);
  
  /* Initialize audio acquisition */
  if (Audio_Init() != AUDIO_OK) {
    printf("Audio_Init FAILED\r\n");
    return;
  }
  printf("Audio_Init OK (16kHz, 16-bit, 1ch)\r\n");

  nx_ip_address_change_notify(&nx_ip,
                              ip_address_change_notify_callback,
                              NULL);

  nx_udp_enable(&nx_ip);

  printf("Starting DHCP...\r\n");
  nx_dhcp_start(&nx_dhcp_client);

  printf("Waiting for IP...\r\n");

  tx_semaphore_get(&IpSemaphore, TX_WAIT_FOREVER);

  nx_ip_address_get(&nx_ip, &IpAddress, &NetMask);

  PRINT_IP_ADDRESS(IpAddress);

  nx_udp_socket_create(&nx_ip,
                       &UdpSocket,
                       "UDP Broadcast",
                       NX_IP_NORMAL,
                       NX_DONT_FRAGMENT,
                       NX_IP_TIME_TO_LIVE,
                       512);

  nx_udp_socket_bind(&UdpSocket, 5000, NX_WAIT_FOREVER);

  printf("UDP socket ready (sending to 10.42.0.1:5001)\r\n");

  /* Start audio acquisition */
  printf("Audio_Start ENTER\r\n");
  if (Audio_Start() != AUDIO_OK)
  {
    printf("Audio_Start FAILED\r\n");
    return;
  }
  printf("Audio_Start OK\r\n");

  last_status_tick = tx_time_get();

  while (1)
  {
    /* Wait for audio buffer to be ready */
    if (Audio_IsBufferReady()) {
      /* Get audio buffer */
      if (Audio_GetBuffer(&audioBuffer) == AUDIO_OK) {

        /* Send the full analysis window as multiple smaller UDP packets. */
        for (uint32_t offset = 0; offset < AUDIO_BUFFER_SIZE; offset += AUDIO_UDP_SAMPLES)
        {
          uint16_t this_count = (uint16_t)((AUDIO_BUFFER_SIZE - offset) < AUDIO_UDP_SAMPLES ? (AUDIO_BUFFER_SIZE - offset) : AUDIO_UDP_SAMPLES);

          hdr.node_id = NODE_ID;
          hdr.packet_type = 0x01; /* raw samples */
          hdr.sequence = sequence_number++;
          hdr.sample_rate = AUDIO_SAMPLE_RATE;
          hdr.sample_count = this_count;

          if (nx_packet_allocate(&nx_app_pool,
                                 &UdpPacket,
                                 NX_UDP_PACKET,
                                 NX_WAIT_FOREVER) != NX_SUCCESS) {
            break;
          }

          if (nx_packet_data_append(UdpPacket,
                                    (VOID *)&hdr,
                                    sizeof(AudioDataHeader_t),
                                    &nx_app_pool,
                                    NX_WAIT_FOREVER) != NX_SUCCESS) {
            nx_packet_release(UdpPacket);
            break;
          }

          if (nx_packet_data_append(UdpPacket,
                                    (VOID *)&audioBuffer.data[offset],
                                    (ULONG)(this_count * sizeof(int16_t)),
                                    &nx_app_pool,
                                    NX_WAIT_FOREVER) != NX_SUCCESS) {
            nx_packet_release(UdpPacket);
            break;
          }

          /* Send UDP packet to Raspberry Pi */
          nx_udp_socket_send(&UdpSocket,
                             UdpPacket,
                             IP_ADDRESS(10,42,0,1),
                             5001);
          packets_sent++;
        }
      }
    }

    /* 1Hz heartbeat on UART so you know it's running */
    {
      ULONG now = tx_time_get();
      if ((now - last_status_tick) >= TX_TIMER_TICKS_PER_SECOND)
      {
        unsigned last_seq = (sequence_number == 0U) ? 0U : (unsigned)(sequence_number - 1U);
        printf("UDP sent=%lu last_seq=%u audio_half=%lu audio_full=%lu audio_err=%lu\r\n",
               packets_sent,
               last_seq,
               (ULONG)audio_half_cb_count,
               (ULONG)audio_full_cb_count,
               (ULONG)audio_err_cb_count);
        last_status_tick = now;
      }
    }
    
    /* Small delay to prevent busy loop */
    tx_thread_sleep(TX_TIMER_TICKS_PER_SECOND / 100);  /* 10ms delay */
  }
}
