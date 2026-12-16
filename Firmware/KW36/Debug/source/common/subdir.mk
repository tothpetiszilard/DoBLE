################################################################################
# Automatically-generated file. Do not edit!
################################################################################

# Add inputs and outputs from these tool invocations to the build variables 
C_SRCS += \
../source/common/ApplMain.c \
../source/common/ble_conn_manager.c \
../source/common/ble_controller_task.c \
../source/common/ble_host_tasks.c \
../source/common/ble_init.c 

C_DEPS += \
./source/common/ApplMain.d \
./source/common/ble_conn_manager.d \
./source/common/ble_controller_task.d \
./source/common/ble_host_tasks.d \
./source/common/ble_init.d 

OBJS += \
./source/common/ApplMain.o \
./source/common/ble_conn_manager.o \
./source/common/ble_controller_task.o \
./source/common/ble_host_tasks.o \
./source/common/ble_init.o 


# Each subdirectory must supply rules for building sources it contributes
source/common/%.o: ../source/common/%.c source/common/subdir.mk
	@echo 'Building file: $<'
	@echo 'Invoking: MCU C Compiler'
	arm-none-eabi-gcc -std=gnu99 -D__REDLIB__ -DCPU_MKW36Z512VHT4_cm0plus -DCPU_MKW36Z512VHT4 -DDEBUG -D__SEMIHOST_HARDFAULT_DISABLE=1 -DFSL_RTOS_FREE_RTOS -DFRDM_KW36 -DFREEDOM -DSDK_DEBUGCONSOLE=1 -DCR_INTEGER_PRINTF -DPRINTF_FLOAT_ENABLE=0 -D__MCUXPRESSO -D__USE_CMSIS -I"/Users/tothpetiszilard/Data/KW36/DoBLE/Tester/KW36/source" -I"/Users/tothpetiszilard/Data/KW36/DoBLE/Tester/KW36" -I"/Users/tothpetiszilard/Data/KW36/DoBLE/Tester/KW36/CMSIS" -I"/Users/tothpetiszilard/Data/KW36/DoBLE/Tester/KW36/framework/OSAbstraction/Interface" -I"/Users/tothpetiszilard/Data/KW36/DoBLE/Tester/KW36/freertos" -I"/Users/tothpetiszilard/Data/KW36/DoBLE/Tester/KW36/framework/Flash/Internal" -I"/Users/tothpetiszilard/Data/KW36/DoBLE/Tester/KW36/framework/Flash/External/Interface" -I"/Users/tothpetiszilard/Data/KW36/DoBLE/Tester/KW36/framework/GPIO" -I"/Users/tothpetiszilard/Data/KW36/DoBLE/Tester/KW36/framework/Keyboard/Interface" -I"/Users/tothpetiszilard/Data/KW36/DoBLE/Tester/KW36/framework/LED/Interface" -I"/Users/tothpetiszilard/Data/KW36/DoBLE/Tester/KW36/framework/common" -I"/Users/tothpetiszilard/Data/KW36/DoBLE/Tester/KW36/framework/MemManager/Interface" -I"/Users/tothpetiszilard/Data/KW36/DoBLE/Tester/KW36/framework/Messaging/Interface" -I"/Users/tothpetiszilard/Data/KW36/DoBLE/Tester/KW36/framework/LowPower/Interface/MKW36Z" -I"/Users/tothpetiszilard/Data/KW36/DoBLE/Tester/KW36/framework/LowPower/Source/MKW36Z" -I"/Users/tothpetiszilard/Data/KW36/DoBLE/Tester/KW36/framework/Panic/Interface" -I"/Users/tothpetiszilard/Data/KW36/DoBLE/Tester/KW36/framework/RNG/Interface" -I"/Users/tothpetiszilard/Data/KW36/DoBLE/Tester/KW36/framework/NVM/Interface" -I"/Users/tothpetiszilard/Data/KW36/DoBLE/Tester/KW36/framework/NVM/Source" -I"/Users/tothpetiszilard/Data/KW36/DoBLE/Tester/KW36/framework/SerialManager/Interface" -I"/Users/tothpetiszilard/Data/KW36/DoBLE/Tester/KW36/framework/SerialManager/Source/UART_Adapter" -I"/Users/tothpetiszilard/Data/KW36/DoBLE/Tester/KW36/framework/SerialManager/Source/SPI_Adapter" -I"/Users/tothpetiszilard/Data/KW36/DoBLE/Tester/KW36/framework/SerialManager/Source/I2C_Adapter" -I"/Users/tothpetiszilard/Data/KW36/DoBLE/Tester/KW36/framework/TimersManager/Interface" -I"/Users/tothpetiszilard/Data/KW36/DoBLE/Tester/KW36/framework/TimersManager/Source" -I"/Users/tothpetiszilard/Data/KW36/DoBLE/Tester/KW36/framework/ModuleInfo" -I"/Users/tothpetiszilard/Data/KW36/DoBLE/Tester/KW36/framework/FunctionLib" -I"/Users/tothpetiszilard/Data/KW36/DoBLE/Tester/KW36/framework/Lists" -I"/Users/tothpetiszilard/Data/KW36/DoBLE/Tester/KW36/framework/SecLib" -I"/Users/tothpetiszilard/Data/KW36/DoBLE/Tester/KW36/bluetooth/host/interface" -I"/Users/tothpetiszilard/Data/KW36/DoBLE/Tester/KW36/source/common" -I"/Users/tothpetiszilard/Data/KW36/DoBLE/Tester/KW36/bluetooth/host/config" -I"/Users/tothpetiszilard/Data/KW36/DoBLE/Tester/KW36/bluetooth/controller/interface" -I"/Users/tothpetiszilard/Data/KW36/DoBLE/Tester/KW36/source/common/gatt_db/macros" -I"/Users/tothpetiszilard/Data/KW36/DoBLE/Tester/KW36/source/common/gatt_db" -I"/Users/tothpetiszilard/Data/KW36/DoBLE/Tester/KW36/bluetooth/profiles/battery" -I"/Users/tothpetiszilard/Data/KW36/DoBLE/Tester/KW36/bluetooth/profiles/device_info" -I"/Users/tothpetiszilard/Data/KW36/DoBLE/Tester/KW36/framework/MWSCoexistence/Interface" -I"/Users/tothpetiszilard/Data/KW36/DoBLE/Tester/KW36/drivers" -I"/Users/tothpetiszilard/Data/KW36/DoBLE/Tester/KW36/framework/DCDC/Interface/MKW36Z" -I"/Users/tothpetiszilard/Data/KW36/DoBLE/Tester/KW36/framework/XCVR/MKW36Z4" -I"/Users/tothpetiszilard/Data/KW36/DoBLE/Tester/KW36/utilities" -I"/Users/tothpetiszilard/Data/KW36/DoBLE/Tester/KW36/startup" -I"/Users/tothpetiszilard/Data/KW36/DoBLE/Tester/KW36/board" -O0 -fno-common -g -gdwarf-4 -Wall -c  -ffunction-sections  -fdata-sections  -ffreestanding  -fno-builtin -imacros "/Users/tothpetiszilard/Data/KW36/DoBLE/Tester/KW36/source/app_preinclude.h" -fmerge-constants -fmacro-prefix-map="$(<D)/"= -mcpu=cortex-m0plus -mthumb -D__REDLIB__ -fstack-usage -specs=redlib.specs -MMD -MP -MF"$(@:%.o=%.d)" -MT"$(@:%.o=%.o)" -MT"$(@:%.o=%.d)" -o "$@" "$<"
	@echo 'Finished building: $<'
	@echo ' '


clean: clean-source-2f-common

clean-source-2f-common:
	-$(RM) ./source/common/ApplMain.d ./source/common/ApplMain.o ./source/common/ble_conn_manager.d ./source/common/ble_conn_manager.o ./source/common/ble_controller_task.d ./source/common/ble_controller_task.o ./source/common/ble_host_tasks.d ./source/common/ble_host_tasks.o ./source/common/ble_init.d ./source/common/ble_init.o

.PHONY: clean-source-2f-common

