################################################################################
# Automatically-generated file. Do not edit!
################################################################################

# Add inputs and outputs from these tool invocations to the build variables 
C_SRCS += \
../framework/XCVR/MKW36Z4/dbg_ram_capture.c \
../framework/XCVR/MKW36Z4/fsl_xcvr.c \
../framework/XCVR/MKW36Z4/fsl_xcvr_trim.c \
../framework/XCVR/MKW36Z4/ifr_radio.c 

C_DEPS += \
./framework/XCVR/MKW36Z4/dbg_ram_capture.d \
./framework/XCVR/MKW36Z4/fsl_xcvr.d \
./framework/XCVR/MKW36Z4/fsl_xcvr_trim.d \
./framework/XCVR/MKW36Z4/ifr_radio.d 

OBJS += \
./framework/XCVR/MKW36Z4/dbg_ram_capture.o \
./framework/XCVR/MKW36Z4/fsl_xcvr.o \
./framework/XCVR/MKW36Z4/fsl_xcvr_trim.o \
./framework/XCVR/MKW36Z4/ifr_radio.o 


# Each subdirectory must supply rules for building sources it contributes
framework/XCVR/MKW36Z4/%.o: ../framework/XCVR/MKW36Z4/%.c framework/XCVR/MKW36Z4/subdir.mk
	@echo 'Building file: $<'
	@echo 'Invoking: MCU C Compiler'
	arm-none-eabi-gcc -std=gnu99 -D__REDLIB__ -DCPU_MKW36Z512VHT4_cm0plus -DCPU_MKW36Z512VHT4 -DDEBUG -D__SEMIHOST_HARDFAULT_DISABLE=1 -DFSL_RTOS_FREE_RTOS -DFRDM_KW36 -DFREEDOM -DSDK_DEBUGCONSOLE=1 -DCR_INTEGER_PRINTF -DPRINTF_FLOAT_ENABLE=0 -D__MCUXPRESSO -D__USE_CMSIS -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/source" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/CMSIS" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/framework/OSAbstraction/Interface" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/freertos" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/framework/Flash/Internal" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/framework/Flash/External/Interface" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/framework/GPIO" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/framework/Keyboard/Interface" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/framework/LED/Interface" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/framework/common" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/framework/MemManager/Interface" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/framework/Messaging/Interface" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/framework/LowPower/Interface/MKW36Z" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/framework/LowPower/Source/MKW36Z" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/framework/OtaSupport/Interface" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/framework/Panic/Interface" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/framework/RNG/Interface" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/framework/NVM/Interface" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/framework/NVM/Source" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/framework/SerialManager/Interface" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/framework/SerialManager/Source/UART_Adapter" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/framework/SerialManager/Source/SPI_Adapter" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/framework/SerialManager/Source/I2C_Adapter" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/framework/TimersManager/Interface" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/framework/TimersManager/Source" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/framework/ModuleInfo" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/framework/FunctionLib" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/framework/Lists" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/framework/SecLib" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/bluetooth/host/interface" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/source/common" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/bluetooth/host/config" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/bluetooth/controller/interface" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/source/common/gatt_db/macros" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/source/common/gatt_db" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/source/common/otap_client" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/bluetooth/profiles/battery" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/bluetooth/profiles/device_info" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/bluetooth/profiles/otap" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/framework/MWSCoexistence/Interface" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/drivers" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/framework/DCDC/Interface/MKW36Z" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/framework/XCVR/MKW36Z4" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/utilities" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/startup" -I"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/board" -O0 -fno-common -g -gdwarf-4 -Wall -c  -ffunction-sections  -fdata-sections  -ffreestanding  -fno-builtin -imacros "/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/source/app_preinclude.h" -fmerge-constants -fmacro-prefix-map="$(<D)/"= -mcpu=cortex-m0plus -mthumb -D__REDLIB__ -fstack-usage -specs=redlib.specs -MMD -MP -MF"$(@:%.o=%.d)" -MT"$(@:%.o=%.o)" -MT"$(@:%.o=%.d)" -o "$@" "$<"
	@echo 'Finished building: $<'
	@echo ' '


clean: clean-framework-2f-XCVR-2f-MKW36Z4

clean-framework-2f-XCVR-2f-MKW36Z4:
	-$(RM) ./framework/XCVR/MKW36Z4/dbg_ram_capture.d ./framework/XCVR/MKW36Z4/dbg_ram_capture.o ./framework/XCVR/MKW36Z4/fsl_xcvr.d ./framework/XCVR/MKW36Z4/fsl_xcvr.o ./framework/XCVR/MKW36Z4/fsl_xcvr_trim.d ./framework/XCVR/MKW36Z4/fsl_xcvr_trim.o ./framework/XCVR/MKW36Z4/ifr_radio.d ./framework/XCVR/MKW36Z4/ifr_radio.o

.PHONY: clean-framework-2f-XCVR-2f-MKW36Z4

