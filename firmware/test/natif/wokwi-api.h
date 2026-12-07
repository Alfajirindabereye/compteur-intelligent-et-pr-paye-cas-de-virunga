/* TALON DE TEST : déclarations de l'API publique des puces Wokwi (docs.wokwi.com/chips-api).
 * Sert seulement à test_puce_pzem.c ; dans Wokwi, le vrai wokwi-api.h est fourni par le simulateur. */
#pragma once
#include <stdbool.h>
#include <stdint.h>
typedef int32_t pin_t;
typedef uint32_t uart_dev_t;
typedef uint32_t timer_t;
enum { LOW = 0, HIGH = 1 };
enum { INPUT = 0, OUTPUT = 1, INPUT_PULLUP = 2, INPUT_PULLDOWN = 3, ANALOG = 4, OUTPUT_LOW = 16, OUTPUT_HIGH = 17 };
pin_t pin_init(const char *name, uint32_t mode);
uint32_t pin_read(pin_t pin);
void pin_write(pin_t pin, uint32_t value);
uint32_t attr_init_float(const char *name, float default_value);
float attr_read_float(uint32_t attr_id);
typedef struct { void *user_data; pin_t rx; pin_t tx; uint32_t baud_rate; void (*rx_data)(void *user_data, uint8_t byte); void (*write_done)(void *user_data); uint32_t reserved[8]; } uart_config_t;
uart_dev_t uart_init(const uart_config_t *config);
bool uart_write(uart_dev_t uart, uint8_t *buffer, uint32_t count);
typedef struct { void *user_data; void (*callback)(void *user_data); uint32_t reserved[8]; } timer_config_t;
timer_t timer_init(const timer_config_t *config);
void timer_start(timer_t timer, uint32_t micros, bool repeat);
uint64_t get_sim_nanos(void);
