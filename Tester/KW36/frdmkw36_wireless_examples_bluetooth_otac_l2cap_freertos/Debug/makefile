################################################################################
# Automatically-generated file. Do not edit!
################################################################################

-include ../makefile.init

RM := rm -rf

# All of the sources participating in the build are defined here
-include sources.mk
-include utilities/subdir.mk
-include startup/subdir.mk
-include source/common/otap_client/subdir.mk
-include source/common/gatt_db/subdir.mk
-include source/common/subdir.mk
-include source/subdir.mk
-include freertos/subdir.mk
-include framework/XCVR/MKW36Z4/cfgs_kw4x_3x_2x/subdir.mk
-include framework/XCVR/MKW36Z4/subdir.mk
-include framework/TimersManager/Source/subdir.mk
-include framework/SerialManager/Source/UART_Adapter/subdir.mk
-include framework/SerialManager/Source/SPI_Adapter/subdir.mk
-include framework/SerialManager/Source/I2C_Adapter/subdir.mk
-include framework/SerialManager/Source/subdir.mk
-include framework/SecLib/subdir.mk
-include framework/Reset/subdir.mk
-include framework/RNG/Source/subdir.mk
-include framework/Panic/Source/subdir.mk
-include framework/OtaSupport/Source/subdir.mk
-include framework/OSAbstraction/Source/subdir.mk
-include framework/NVM/Source/subdir.mk
-include framework/ModuleInfo/subdir.mk
-include framework/Messaging/Source/subdir.mk
-include framework/MemManager/Source/subdir.mk
-include framework/MWSCoexistence/Source/subdir.mk
-include framework/LowPower/Source/MKW36Z/subdir.mk
-include framework/Lists/subdir.mk
-include framework/LED/Source/subdir.mk
-include framework/Keyboard/Source/subdir.mk
-include framework/GPIO/subdir.mk
-include framework/FunctionLib/subdir.mk
-include framework/Flash/Internal/subdir.mk
-include framework/Flash/External/Source/subdir.mk
-include framework/DCDC/Source/MKW36Z/subdir.mk
-include drivers/subdir.mk
-include board/subdir.mk
-include bluetooth/profiles/otap/subdir.mk
-include bluetooth/profiles/device_info/subdir.mk
-include bluetooth/profiles/battery/subdir.mk
-include bluetooth/host/config/subdir.mk
-include CMSIS/subdir.mk
ifneq ($(MAKECMDGOALS),clean)
ifneq ($(strip $(C_DEPS)),)
-include $(C_DEPS)
endif
endif

-include ../makefile.defs

OPTIONAL_TOOL_DEPS := \
$(wildcard ../makefile.defs) \
$(wildcard ../makefile.init) \
$(wildcard ../makefile.targets) \


BUILD_ARTIFACT_NAME := frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos
BUILD_ARTIFACT_EXTENSION := axf
BUILD_ARTIFACT_PREFIX :=
BUILD_ARTIFACT := $(BUILD_ARTIFACT_PREFIX)$(BUILD_ARTIFACT_NAME)$(if $(BUILD_ARTIFACT_EXTENSION),.$(BUILD_ARTIFACT_EXTENSION),)

# Add inputs and outputs from these tool invocations to the build variables 

# All Target
all:
	+@$(MAKE) --no-print-directory main-build && $(MAKE) --no-print-directory post-build

# Main-build Target
main-build: frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos.axf

# Tool invocations
frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos.axf: $(OBJS) $(USER_OBJS) makefile $(OPTIONAL_TOOL_DEPS)
	@echo 'Building target: $@'
	@echo 'Invoking: MCU Linker'
	arm-none-eabi-gcc -L"/Users/tothpetiszilard/Data/KW36/frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos/libs" -Xlinker -Map="frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos.map" -Xlinker --gc-sections -Xlinker -print-memory-usage -Xlinker --defsym=gUseNVMLink_d=1 -Xlinker --defsym=gUseBootloaderLink_d=1 -Xlinker --defsym=__ram_vector_table__=1 -Xlinker --sort-section=alignment -Xlinker --cref -mcpu=cortex-m0plus -mthumb -T frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos_Debug.ld -o "frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos.axf" $(OBJS) $(USER_OBJS) $(LIBS) -lm -lc -lgcc -lnosys -l_ble_kw36z_controller_gcc -l_ble_5-0_host_peripheral_cm0p_gcc -l_crypto_m0
	@echo 'Finished building target: $@'
	@echo ' '

# Other Targets
clean:
	-$(RM) frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos.axf
	-@echo ' '

post-build:
	-@echo 'Performing post-build steps'
	-arm-none-eabi-size "frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos.axf"; # arm-none-eabi-objcopy -v -O binary "frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos.axf" "frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos.bin" ; # checksum -p MKW36Z512xxx4 -d "frdmkw36_wireless_examples_bluetooth_otac_l2cap_freertos.bin";
	-@echo ' '

.PHONY: all clean dependents main-build post-build

-include ../makefile.targets
