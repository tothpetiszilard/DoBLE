################################################################################
# Automatically-generated file. Do not edit!
################################################################################

# Add inputs and outputs from these tool invocations to the build variables 
C_SRCS += \
../framework/XCVR/MKW36Z4/cfgs_kw4x_3x_2x/fsl_xcvr_ant_config.c \
../framework/XCVR/MKW36Z4/cfgs_kw4x_3x_2x/fsl_xcvr_ble_config.c \
../framework/XCVR/MKW36Z4/cfgs_kw4x_3x_2x/fsl_xcvr_common_config.c \
../framework/XCVR/MKW36Z4/cfgs_kw4x_3x_2x/fsl_xcvr_gfsk_bt_0p3_h_0p5_config.c \
../framework/XCVR/MKW36Z4/cfgs_kw4x_3x_2x/fsl_xcvr_gfsk_bt_0p5_h_0p32_config.c \
../framework/XCVR/MKW36Z4/cfgs_kw4x_3x_2x/fsl_xcvr_gfsk_bt_0p5_h_0p5_config.c \
../framework/XCVR/MKW36Z4/cfgs_kw4x_3x_2x/fsl_xcvr_gfsk_bt_0p5_h_0p7_config.c \
../framework/XCVR/MKW36Z4/cfgs_kw4x_3x_2x/fsl_xcvr_gfsk_bt_0p5_h_1p0_config.c \
../framework/XCVR/MKW36Z4/cfgs_kw4x_3x_2x/fsl_xcvr_gfsk_bt_0p7_h_0p5_config.c \
../framework/XCVR/MKW36Z4/cfgs_kw4x_3x_2x/fsl_xcvr_mode_datarate_config.c \
../framework/XCVR/MKW36Z4/cfgs_kw4x_3x_2x/fsl_xcvr_msk_config.c \
../framework/XCVR/MKW36Z4/cfgs_kw4x_3x_2x/fsl_xcvr_zgbe_config.c 

C_DEPS += \
./framework/XCVR/MKW36Z4/cfgs_kw4x_3x_2x/fsl_xcvr_ant_config.d \
./framework/XCVR/MKW36Z4/cfgs_kw4x_3x_2x/fsl_xcvr_ble_config.d \
./framework/XCVR/MKW36Z4/cfgs_kw4x_3x_2x/fsl_xcvr_common_config.d \
./framework/XCVR/MKW36Z4/cfgs_kw4x_3x_2x/fsl_xcvr_gfsk_bt_0p3_h_0p5_config.d \
./framework/XCVR/MKW36Z4/cfgs_kw4x_3x_2x/fsl_xcvr_gfsk_bt_0p5_h_0p32_config.d \
./framework/XCVR/MKW36Z4/cfgs_kw4x_3x_2x/fsl_xcvr_gfsk_bt_0p5_h_0p5_config.d \
./framework/XCVR/MKW36Z4/cfgs_kw4x_3x_2x/fsl_xcvr_gfsk_bt_0p5_h_0p7_config.d \
./framework/XCVR/MKW36Z4/cfgs_kw4x_3x_2x/fsl_xcvr_gfsk_bt_0p5_h_1p0_config.d \
./framework/XCVR/MKW36Z4/cfgs_kw4x_3x_2x/fsl_xcvr_gfsk_bt_0p7_h_0p5_config.d \
./framework/XCVR/MKW36Z4/cfgs_kw4x_3x_2x/fsl_xcvr_mode_datarate_config.d \
./framework/XCVR/MKW36Z4/cfgs_kw4x_3x_2x/fsl_xcvr_msk_config.d \
./framework/XCVR/MKW36Z4/cfgs_kw4x_3x_2x/fsl_xcvr_zgbe_config.d 

OBJS += \
./framework/XCVR/MKW36Z4/cfgs_kw4x_3x_2x/fsl_xcvr_ant_config.o \
./framework/XCVR/MKW36Z4/cfgs_kw4x_3x_2x/fsl_xcvr_ble_config.o \
./framework/XCVR/MKW36Z4/cfgs_kw4x_3x_2x/fsl_xcvr_common_config.o \
./framework/XCVR/MKW36Z4/cfgs_kw4x_3x_2x/fsl_xcvr_gfsk_bt_0p3_h_0p5_config.o \
./framework/XCVR/MKW36Z4/cfgs_kw4x_3x_2x/fsl_xcvr_gfsk_bt_0p5_h_0p32_config.o \
./framework/XCVR/MKW36Z4/cfgs_kw4x_3x_2x/fsl_xcvr_gfsk_bt_0p5_h_0p5_config.o \
./framework/XCVR/MKW36Z4/cfgs_kw4x_3x_2x/fsl_xcvr_gfsk_bt_0p5_h_0p7_config.o \
./framework/XCVR/MKW36Z4/cfgs_kw4x_3x_2x/fsl_xcvr_gfsk_bt_0p5_h_1p0_config.o \
./framework/XCVR/MKW36Z4/cfgs_kw4x_3x_2x/fsl_xcvr_gfsk_bt_0p7_h_0p5_config.o \
./framework/XCVR/MKW36Z4/cfgs_kw4x_3x_2x/fsl_xcvr_mode_datarate_config.o \
./framework/XCVR/MKW36Z4/cfgs_kw4x_3x_2x/fsl_xcvr_msk_config.o \
./framework/XCVR/MKW36Z4/cfgs_kw4x_3x_2x/fsl_xcvr_zgbe_config.o 


# Each subdirectory must supply rules for building sources it contributes
framework/XCVR/MKW36Z4/cfgs_kw4x_3x_2x/%.o: ../framework/XCVR/MKW36Z4/cfgs_kw4x_3x_2x/%.c framework/XCVR/MKW36Z4/cfgs_kw4x_3x_2x/subdir.mk
	@echo 'Building file: $<'
	@echo 'Invoking: MCU C Compiler'
	arm-none-eabi-gcc -std=gnu99 -D__REDLIB__ -DCPU_MKW36Z512VHT4_cm0plus -DCPU_MKW36Z512VHT4 -DDEBUG -D__SEMIHOST_HARDFAULT_DISABLE=1 -DFSL_RTOS_FREE_RTOS -DFRDM_KW36 -DFREEDOM -DSDK_DEBUGCONSOLE=1 -DCR_INTEGER_PRINTF -DPRINTF_FLOAT_ENABLE=0 -D__MCUXPRESSO -D__USE_CMSIS -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/source" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/CMSIS" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/framework/OSAbstraction/Interface" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/freertos" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/framework/Flash/Internal" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/framework/Flash/External/Interface" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/framework/GPIO" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/framework/Keyboard/Interface" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/framework/LED/Interface" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/framework/common" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/framework/MemManager/Interface" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/framework/Messaging/Interface" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/framework/LowPower/Interface/MKW36Z" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/framework/LowPower/Source/MKW36Z" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/framework/OtaSupport/Interface" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/framework/Panic/Interface" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/framework/RNG/Interface" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/framework/NVM/Interface" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/framework/NVM/Source" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/framework/SerialManager/Interface" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/framework/SerialManager/Source/UART_Adapter" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/framework/SerialManager/Source/SPI_Adapter" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/framework/SerialManager/Source/I2C_Adapter" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/framework/TimersManager/Interface" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/framework/TimersManager/Source" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/framework/ModuleInfo" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/framework/FunctionLib" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/framework/Lists" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/framework/SecLib" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/bluetooth/host/interface" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/source/common" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/bluetooth/host/config" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/bluetooth/controller/interface" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/source/common/gatt_db/macros" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/source/common/gatt_db" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/source/common/otap_client" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/bluetooth/profiles/battery" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/bluetooth/profiles/device_info" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/bluetooth/profiles/otap" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/framework/MWSCoexistence/Interface" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/drivers" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/framework/DCDC/Interface/MKW36Z" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/framework/XCVR/MKW36Z4" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/utilities" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/startup" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/board" -O0 -fno-common -g -gdwarf-4 -Wall -c  -ffunction-sections  -fdata-sections  -ffreestanding  -fno-builtin -imacros "/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/source/app_preinclude.h" -fmerge-constants -fmacro-prefix-map="$(<D)/"= -mcpu=cortex-m0plus -mthumb -D__REDLIB__ -fstack-usage -specs=redlib.specs -MMD -MP -MF"$(@:%.o=%.d)" -MT"$(@:%.o=%.o)" -MT"$(@:%.o=%.d)" -o "$@" "$<"
	@echo 'Finished building: $<'
	@echo ' '


clean: clean-framework-2f-XCVR-2f-MKW36Z4-2f-cfgs_kw4x_3x_2x

clean-framework-2f-XCVR-2f-MKW36Z4-2f-cfgs_kw4x_3x_2x:
	-$(RM) ./framework/XCVR/MKW36Z4/cfgs_kw4x_3x_2x/fsl_xcvr_ant_config.d ./framework/XCVR/MKW36Z4/cfgs_kw4x_3x_2x/fsl_xcvr_ant_config.o ./framework/XCVR/MKW36Z4/cfgs_kw4x_3x_2x/fsl_xcvr_ble_config.d ./framework/XCVR/MKW36Z4/cfgs_kw4x_3x_2x/fsl_xcvr_ble_config.o ./framework/XCVR/MKW36Z4/cfgs_kw4x_3x_2x/fsl_xcvr_common_config.d ./framework/XCVR/MKW36Z4/cfgs_kw4x_3x_2x/fsl_xcvr_common_config.o ./framework/XCVR/MKW36Z4/cfgs_kw4x_3x_2x/fsl_xcvr_gfsk_bt_0p3_h_0p5_config.d ./framework/XCVR/MKW36Z4/cfgs_kw4x_3x_2x/fsl_xcvr_gfsk_bt_0p3_h_0p5_config.o ./framework/XCVR/MKW36Z4/cfgs_kw4x_3x_2x/fsl_xcvr_gfsk_bt_0p5_h_0p32_config.d ./framework/XCVR/MKW36Z4/cfgs_kw4x_3x_2x/fsl_xcvr_gfsk_bt_0p5_h_0p32_config.o ./framework/XCVR/MKW36Z4/cfgs_kw4x_3x_2x/fsl_xcvr_gfsk_bt_0p5_h_0p5_config.d ./framework/XCVR/MKW36Z4/cfgs_kw4x_3x_2x/fsl_xcvr_gfsk_bt_0p5_h_0p5_config.o ./framework/XCVR/MKW36Z4/cfgs_kw4x_3x_2x/fsl_xcvr_gfsk_bt_0p5_h_0p7_config.d ./framework/XCVR/MKW36Z4/cfgs_kw4x_3x_2x/fsl_xcvr_gfsk_bt_0p5_h_0p7_config.o ./framework/XCVR/MKW36Z4/cfgs_kw4x_3x_2x/fsl_xcvr_gfsk_bt_0p5_h_1p0_config.d ./framework/XCVR/MKW36Z4/cfgs_kw4x_3x_2x/fsl_xcvr_gfsk_bt_0p5_h_1p0_config.o ./framework/XCVR/MKW36Z4/cfgs_kw4x_3x_2x/fsl_xcvr_gfsk_bt_0p7_h_0p5_config.d ./framework/XCVR/MKW36Z4/cfgs_kw4x_3x_2x/fsl_xcvr_gfsk_bt_0p7_h_0p5_config.o ./framework/XCVR/MKW36Z4/cfgs_kw4x_3x_2x/fsl_xcvr_mode_datarate_config.d ./framework/XCVR/MKW36Z4/cfgs_kw4x_3x_2x/fsl_xcvr_mode_datarate_config.o ./framework/XCVR/MKW36Z4/cfgs_kw4x_3x_2x/fsl_xcvr_msk_config.d ./framework/XCVR/MKW36Z4/cfgs_kw4x_3x_2x/fsl_xcvr_msk_config.o ./framework/XCVR/MKW36Z4/cfgs_kw4x_3x_2x/fsl_xcvr_zgbe_config.d ./framework/XCVR/MKW36Z4/cfgs_kw4x_3x_2x/fsl_xcvr_zgbe_config.o

.PHONY: clean-framework-2f-XCVR-2f-MKW36Z4-2f-cfgs_kw4x_3x_2x

